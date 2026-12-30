package giveback

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// world is a computer with one GPU and a clock that the test moves.
type world struct {
	w     *Watch
	now   time.Time
	model string
	free  int64
	fails error
	stops int
}

func newWorld(after time.Duration) *world {
	x := &world{now: time.Date(2026, 12, 30, 9, 0, 0, 0, time.UTC), model: "m.gguf", free: 2000}
	x.w = &Watch{
		Loaded: func() string { return x.model },
		Unload: func(context.Context) error {
			if x.fails != nil {
				return x.fails
			}
			x.stops++
			x.model = ""
			return nil
		},
		After: func() time.Duration { return after },
		GPUs: func(context.Context) gpu.Result {
			return gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", VRAMTotalMiB: 8192, VRAMFreeMiB: x.free}}}
		},
		Logf: func(string, ...any) {}, Now: func() time.Time { return x.now }, Drain: 100 * time.Millisecond,
	}
	return x
}

func (x *world) look() { x.w.look(context.Background()) }

func (x *world) request(t *testing.T) (string, func()) {
	t.Helper()
	model, done, err := x.w.Begin(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	return model, done
}

func TestAModelThatNobodyUsesIsStopped(t *testing.T) {
	x := newWorld(time.Hour)
	_, done := x.request(t)
	x.now = x.now.Add(3 * time.Hour) // a long answer
	x.look()
	if x.stops != 0 {
		t.Fatal("stopped while a request was on its way")
	}
	done()
	done() // a second time counts for nothing
	x.now = x.now.Add(59 * time.Minute)
	x.look()
	if x.stops != 0 || x.w.Why() != "" {
		t.Fatal("stopped too soon")
	}
	x.now = x.now.Add(time.Minute)
	x.look()
	if x.stops != 1 || x.w.Why() != NotUsed {
		t.Fatalf("stops %d, why %q", x.stops, x.w.Why())
	}
	// The next request learns which one it was, once.
	model, done := x.request(t)
	defer done()
	if model != "m.gguf" || x.w.Why() != "" {
		t.Errorf("model %q, why %q", model, x.w.Why())
	}
	if again, done := x.request(t); again != "" {
		t.Errorf("a second time: %q", again)
	} else {
		done()
	}
}

func TestNeverMeansNever(t *testing.T) {
	x := newWorld(0)
	_, done := x.request(t)
	done()
	x.now = x.now.Add(1000 * time.Hour)
	x.look()
	if x.stops != 0 {
		t.Error("stopped")
	}
}

func TestAnotherProgramNeedsTheMemory(t *testing.T) {
	x := newWorld(0)
	x.look()
	x.free = MinFreeMiB - 1
	x.look()
	if x.stops != 0 {
		t.Fatal("one look is enough: a program that starts can take a lot for a moment")
	}
	x.free = MinFreeMiB
	x.look() // it was for a moment
	x.free = 0
	x.look()
	if x.stops != 0 {
		t.Fatal("the looks weren't in a row")
	}
	_, done := x.request(t)
	defer done() // an answer that doesn't end
	x.look()
	if x.stops != 1 || x.w.Why() != MemoryNeeded {
		t.Fatalf("stops %d, why %q", x.stops, x.w.Why())
	}
}

// The model was loaded beside the other program, so it would only be stopped
// and loaded again and again.
func TestAGPUThatWasFullBeforeIsLeftOut(t *testing.T) {
	x := newWorld(0)
	x.free = 10
	for range 5 {
		x.look()
	}
	if x.stops != 0 {
		t.Fatal("stopped")
	}
	// A GPU counts for the model that runs now only.
	x.free = 2000
	x.look()
	x.model, x.free = "other.gguf", 10
	for range 5 {
		x.look()
	}
	if x.stops != 0 {
		t.Error("stopped for what was before this model")
	}
}

func TestWhatIsNotKnownStopsNothing(t *testing.T) {
	for name, g := range map[string]gpu.Info{
		"the driver doesn't say": {VRAMTotalMiB: 8192, VRAMFreeMiB: -1},
		"memory of the computer": {VRAMTotalMiB: 8192, VRAMFreeMiB: 10, Unified: true},
	} {
		x := newWorld(0)
		x.look() // enough
		x.w.GPUs = func(context.Context) gpu.Result { return gpu.Result{GPUs: []gpu.Info{g}} }
		for range 5 {
			x.look()
		}
		if x.stops != 0 {
			t.Error(name)
		}
	}
}

// A request that comes while a model is being stopped waits, so it never gets
// an engine that is about to end.
func TestARequestWaitsWhileAModelIsStopped(t *testing.T) {
	x := newWorld(0)
	in, out := make(chan struct{}), make(chan struct{})
	unload := x.w.Unload
	x.w.Unload = func(ctx context.Context) error { close(in); <-out; return unload(ctx) }
	go x.w.stop(context.Background(), MemoryNeeded)
	<-in
	short, cancel := context.WithTimeout(context.Background(), 30*time.Millisecond)
	defer cancel()
	if _, _, err := x.w.Begin(short); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("it didn't wait: %v", err)
	}
	got := make(chan string)
	go func() { model, done, _ := x.w.Begin(context.Background()); done(); got <- model }()
	close(out)
	if model := <-got; model != "m.gguf" {
		t.Errorf("model %q", model)
	}
}

func TestAModelThatCannotBeStoppedIsTriedAgain(t *testing.T) {
	x := newWorld(time.Hour)
	x.look()
	x.now = x.now.Add(time.Hour)
	x.fails = errors.New("no")
	x.look()
	if x.w.Why() != "" {
		t.Error("it says that the model was stopped")
	}
	x.fails = nil
	x.look()
	if x.stops != 1 {
		t.Error("not tried again")
	}
}

// The model is stopped when a pause begins. One that the person starts during
// it stops soon after the answer, and after the pause all is as before.
func TestAPauseGivesTheMemoryBack(t *testing.T) {
	x := newWorld(time.Hour)
	paused := false
	x.w.Paused = func() bool { return paused }
	_, done := x.request(t)
	done()
	x.look()
	paused = true
	x.look()
	if x.stops != 1 || x.w.Why() != Paused {
		t.Fatalf("at the beginning: %d, %q", x.stops, x.w.Why())
	}
	_, done = x.request(t)
	x.model = "m.gguf"
	x.now = x.now.Add(time.Hour)
	x.look()
	if x.stops != 1 {
		t.Fatal("stopped in the middle of an answer")
	}
	done()
	x.now = x.now.Add(AfterInPause - time.Second)
	x.look()
	if x.stops != 1 {
		t.Fatal("stopped too soon")
	}
	x.now = x.now.Add(time.Second)
	x.look()
	if x.stops != 2 || x.w.Why() != Paused {
		t.Fatalf("after the answer: %d, %q", x.stops, x.w.Why())
	}
	paused, x.model = false, "m.gguf"
	_, done = x.request(t)
	done()
	x.now = x.now.Add(59 * time.Minute)
	x.look()
	if x.stops != 2 {
		t.Fatal("stopped after the pause")
	}
}

// A pause that begins in the middle of an answer gives it time to end, and a
// NODE that starts while it is paused has no model to stop.
func TestAPauseInTheMiddleOfAnAnswer(t *testing.T) {
	x := newWorld(0)
	x.w.Paused = func() bool { return true }
	_, done := x.request(t)
	defer done()
	begun := time.Now()
	x.look()
	if x.stops != 1 || time.Since(begun) < x.w.Drain {
		t.Fatalf("%d after %v", x.stops, time.Since(begun))
	}
}

// After the computer slept the model is asked for a word, once, and stopped
// when it doesn't answer.
func TestTheModelIsAskedAfterSleep(t *testing.T) {
	x := newWorld(0)
	asked, answer := 0, error(nil)
	x.w.Check = func(ctx context.Context) error {
		if _, ok := ctx.Deadline(); !ok {
			t.Error("it can wait for ever")
		}
		asked++
		return answer
	}
	x.look()
	for range 3 { // awake
		x.now = x.now.Add(Every)
		x.look()
	}
	if asked != 0 {
		t.Fatal("asked without a reason")
	}
	x.now = x.now.Add(8 * time.Hour)
	_, done := x.request(t)
	x.look()
	if asked != 0 {
		t.Fatal("asked in the middle of an answer")
	}
	done()
	for range 3 {
		x.now = x.now.Add(Every)
		x.look()
	}
	if asked != 1 || x.stops != 0 {
		t.Fatalf("it answers: asked %d, stopped %d", asked, x.stops)
	}
	answer = errors.New("the GPU is lost")
	x.now = x.now.Add(8 * time.Hour)
	x.look()
	if asked != 2 || x.stops != 1 || x.w.Why() != AfterSleep {
		t.Fatalf("it doesn't: asked %d, stopped %d, %q", asked, x.stops, x.w.Why())
	}
	// The next request loads the same one.
	model, done := x.request(t)
	defer done()
	if model != "m.gguf" {
		t.Errorf("the model: %q", model)
	}
}

// Without a model there is nothing to ask, also not later about a new one.
func TestNothingToAskAfterSleep(t *testing.T) {
	x := newWorld(0)
	x.w.Check = func(context.Context) error { t.Error("asked"); return nil }
	x.look()
	x.model, x.now = "", x.now.Add(8*time.Hour)
	x.look()
	x.model, x.now = "m.gguf", x.now.Add(Every)
	x.look()
}
