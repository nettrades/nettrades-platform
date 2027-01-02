package engine_test

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/supervisor"
)

// #296: a model starts with what the person chose for it. A change counts from
// the next question on, which starts the model again; without a change it
// keeps running.
func TestAModelStartsAgainWithWhatWasChosen(t *testing.T) {
	dir, ctx := t.TempDir(), context.Background()
	if err := os.WriteFile(filepath.Join(dir, "a.gguf"), []byte("x"), 0o644); err != nil {
		t.Fatal(err)
	}
	var chosen []string
	var unreadable error
	var admitted []string
	m := engine.New(engine.Config{
		ServerBin: os.Args[0], ModelsDir: dir, ReadyWithin: 15 * time.Second, Logf: t.Logf, ExtraArgs: []string{"-ngl", "99"},
		Super:  supervisor.Config{Env: append(os.Environ(), "NT_FAKE_LLAMA=1"), StopTimeout: time.Second},
		Chosen: func(context.Context, string) ([]string, error) { return chosen, unreadable },
		Admit: func(_ context.Context, _, releasing string) error {
			admitted = append(admitted, filepath.Base(releasing))
			return nil
		},
	})
	defer m.Close(ctx)
	ask := func() int {
		t.Helper()
		if _, err := m.Ensure(ctx, "a.gguf"); err != nil {
			t.Fatal(err)
		}
		return m.Status().PID
	}
	first := ask()
	if again := ask(); again != first {
		t.Fatal("nothing changed, so it keeps running")
	}
	chosen = []string{"-ngl", "0"}
	second := ask()
	if second == first {
		t.Fatal("the new choice must start it again")
	}
	if again := ask(); again != second {
		t.Fatal("once is enough")
	}
	// Its own memory becomes free before it starts again.
	if len(admitted) != 2 || admitted[0] != "." || admitted[1] != "a.gguf" {
		t.Fatalf("the memory check was asked with %v", admitted)
	}
	// Settings that can't be read don't pass for none.
	unreadable = errors.New("the disk says no")
	if _, err := m.Ensure(ctx, "a.gguf"); !errors.Is(err, unreadable) {
		t.Fatalf("%v", err)
	}
	if m.Status().PID != second {
		t.Fatal("the model that runs stays")
	}
}
