package standby

import (
	"context"
	"errors"
	"testing"
	"testing/synctest"
	"time"
)

// world is a computer with its models; its time is that of synctest.
type world struct {
	*Keeper
	want, loaded string
	files        map[string]string // name: SHA-256
	busy, coming bool
	fail         error
	fetches      int
	loads        []time.Duration
}

func aWorld(t *testing.T, want string, files map[string]string) *world {
	w := &world{want: want, files: files}
	begun := time.Now()
	w.Keeper = &Keeper{
		Want: func() string { return w.want }, Free: func() bool { return !w.busy }, Loaded: func() string { return w.loaded },
		Digest: func(_ context.Context, name string) (string, error) { return w.files[name], nil },
		Find: func(_ context.Context, sum string) (string, bool, error) {
			for name, s := range w.files {
				if s == sum {
					return name, false, nil
				}
			}
			return "", w.coming, nil
		},
		Fetch: func(context.Context, string) error { w.fetches++; w.coming = true; return nil },
		Load: func(_ context.Context, name, instead string) error {
			w.loads = append(w.loads, time.Since(begun))
			if w.loaded != instead {
				return ErrTaken
			}
			if w.fail == nil {
				w.loaded = name
			}
			return w.fail
		},
		NoRoom: func(err error) bool { return err.Error() == "no room" },
		Logf:   t.Logf,
	}
	return w
}

// after looks as often as Run does, for so long, and says what the state is.
func (w *world) after(d time.Duration) string {
	for end := time.Now().Add(d); time.Now().Before(end); time.Sleep(Every) {
		w.look(context.Background())
	}
	return w.State()
}

func is(t *testing.T, got, want string) {
	t.Helper()
	if got != want {
		t.Fatalf("%q, not %q", got, want)
	}
}

func TestAComputerWithNobodyAtItLoadsItsModel(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		w := aWorld(t, "s1", map[string]string{"a": "s1", "b": "s2"})
		is(t, w.after(Every), Ready)
		is(t, w.loaded, "a")
		// It loaded that one itself, so another choice takes its place.
		w.want = "s2"
		is(t, w.after(Every), Ready)
		is(t, w.loaded, "b")
		w.want = ""
		is(t, w.after(Every), None)
		is(t, w.loaded, "b") // it goes when nobody uses it, as every model
	})
}

func TestThePersonComesFirst(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		w := aWorld(t, "s1", map[string]string{"a": "s1", "b": "s2"})
		w.loaded = "b"
		is(t, w.after(time.Hour), Other)
		// They stopped it: not at once, or their game would find no memory.
		w.loaded = ""
		is(t, w.after(Settle-Every), Waiting)
		is(t, w.after(2*Every), Ready)
		// A pause, in which the model is stopped.
		w.busy, w.loaded = true, ""
		is(t, w.after(time.Hour), Waiting)
		w.busy = false
		is(t, w.after(Every), Ready)
	})
}

func TestAModelThatThePersonLoadsMeanwhileStays(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		w := aWorld(t, "s1", map[string]string{"a": "s1", "b": "s2"})
		load := w.Load
		w.Load = func(ctx context.Context, name, instead string) error { w.loaded = "b"; return load(ctx, name, instead) }
		is(t, w.after(Every), Other)
		is(t, w.loaded, "b")
	})
}

func TestItGetsTheModelFromTheCoordinator(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		w := aWorld(t, "s1", map[string]string{})
		is(t, w.after(time.Hour), Downloading)
		if w.fetches != 1 {
			t.Fatalf("asked %d times", w.fetches)
		}
		// It ended without the file: begun again, and not at once.
		w.coming = false
		is(t, w.after(Every), Failed)
		is(t, w.after(2*pauseMin), Downloading)
		w.coming, w.files["a"] = false, "s1"
		is(t, w.after(Every), Ready)
	})
}

func TestAfterAFailureItWaitsLongerEachTime(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		w := aWorld(t, "s1", map[string]string{"a": "s1"})
		w.fail = errors.New("no room")
		is(t, w.after(5*time.Hour), NoRoom)
		if n := len(w.loads); n < 10 || n > 16 || w.loads[1]-w.loads[0] > 2*pauseMin || w.loads[n-1]-w.loads[n-2] < pauseMax {
			t.Errorf("tried after %v", w.loads)
		}
		w.fail = errors.New("broken")
		is(t, w.after(pauseMax+Every), Failed)
		w.fail = nil
		is(t, w.after(pauseMax+Every), Ready)
	})
}
