package engine_test

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/supervisor"
)

// #102: the engine asks the memory check before it starts or swaps
// llama-server, with the model being loaded and the one it replaces. A
// refusal starts nothing and leaves the loaded model as it was.

type admitCall struct{ path, releasing string }

func newAdmitManager(t *testing.T, refuse func(path string) error) (*engine.Manager, *[]admitCall, *sync.Mutex) {
	t.Helper()
	dir := t.TempDir()
	for _, n := range []string{"a.gguf", "b.gguf"} {
		os.WriteFile(filepath.Join(dir, n), []byte("x"), 0o644)
	}
	var mu sync.Mutex
	var calls []admitCall
	m := engine.New(engine.Config{
		ServerBin:   os.Args[0],
		ModelsDir:   dir,
		ReadyWithin: 15 * time.Second,
		Logf:        t.Logf,
		Super: supervisor.Config{
			Env:         append(os.Environ(), "NT_FAKE_LLAMA=1"),
			StopTimeout: time.Second,
		},
		Admit: func(_ context.Context, path, releasing string) error {
			mu.Lock()
			calls = append(calls, admitCall{filepath.Base(path), filepath.Base(releasing)})
			mu.Unlock()
			return refuse(path)
		},
	})
	return m, &calls, &mu
}

var errNoRoom = errors.New("no room")

func TestARefusedModelStartsNothing(t *testing.T) {
	m, calls, _ := newAdmitManager(t, func(string) error { return errNoRoom })
	defer m.Close(context.Background())
	if _, err := m.Ensure(context.Background(), "a.gguf"); !errors.Is(err, errNoRoom) {
		t.Fatalf("the check's error must be returned: %v", err)
	}
	if st := m.Status(); st.State != supervisor.StateStopped || m.Current() != "" {
		t.Fatalf("nothing may start: %+v current=%q", st, m.Current())
	}
	if len(*calls) != 1 || (*calls)[0].path != "a.gguf" || (*calls)[0].releasing != "." {
		t.Fatalf("calls = %+v", *calls)
	}
}

func TestTheCheckRunsOnSwapsWithTheModelReplacedButNotForTheLoadedModel(t *testing.T) {
	refuseB := func(p string) error {
		if filepath.Base(p) == "b.gguf" {
			return errNoRoom
		}
		return nil
	}
	m, calls, mu := newAdmitManager(t, refuseB)
	ctx := context.Background()
	defer m.Close(ctx)
	if _, err := m.Ensure(ctx, "a.gguf"); err != nil {
		t.Fatal(err)
	}
	pid := m.Status().PID
	if _, err := m.Ensure(ctx, "a.gguf"); err != nil {
		t.Fatal(err)
	}
	if _, err := m.Ensure(ctx, "b.gguf"); !errors.Is(err, errNoRoom) {
		t.Fatalf("b must be refused: %v", err)
	}
	if m.Current() != "a.gguf" || m.Status().PID != pid || m.Status().State != supervisor.StateRunning {
		t.Fatalf("a refused swap leaves a running: current=%q %+v", m.Current(), m.Status())
	}
	mu.Lock()
	defer mu.Unlock()
	want := []admitCall{{"a.gguf", "."}, {"b.gguf", "a.gguf"}}
	if len(*calls) != len(want) || (*calls)[0] != want[0] || (*calls)[1] != want[1] {
		t.Fatalf("calls = %+v, want %+v (no check for the model already running)", *calls, want)
	}
}
