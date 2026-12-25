package engine_test

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/supervisor"
)

func TestDeleteRemovesAModelAndStopsItFirst(t *testing.T) {
	m, dir := newManager(t)
	ctx := context.Background()
	defer m.Close(ctx)
	if _, err := m.Ensure(ctx, "a.gguf"); err != nil {
		t.Fatal(err)
	}
	pid := m.Status().PID

	// Another model than the loaded one: the engine keeps running.
	fi, err := os.Stat(filepath.Join(dir, "b.gguf"))
	if err != nil {
		t.Fatal(err)
	}
	if n, err := m.Delete(ctx, "b.gguf"); err != nil || n != fi.Size() {
		t.Fatalf("%d %v, want %d", n, err, fi.Size())
	}
	if m.Current() != "a.gguf" || m.Status().PID != pid {
		t.Error("deleting another model must not stop the loaded one")
	}
	if _, err := m.Ensure(ctx, "b.gguf"); !errors.Is(err, engine.ErrNoSuchModel) {
		t.Errorf("a deleted model: %v", err)
	}

	// The loaded one: stopped, then deleted.
	if _, err := m.Delete(ctx, "a.gguf"); err != nil {
		t.Fatal(err)
	}
	if m.Current() != "" || m.Status().State != supervisor.StateStopped {
		t.Errorf("after deleting the loaded model: %q %+v", m.Current(), m.Status())
	}
	if ms, _ := m.Models(); len(ms) != 0 {
		t.Errorf("still listed: %+v", ms)
	}
}

func TestDeleteTouchesOnlyModels(t *testing.T) {
	m, dir := newManager(t)
	keep := filepath.Join(dir, "notes.txt")
	outside := filepath.Join(t.TempDir(), "x.gguf")
	for _, p := range []string{keep, outside} {
		if err := os.WriteFile(p, []byte("keep"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	for _, name := range []string{"notes.txt", "../x.gguf", outside, "", ".", "nope.gguf"} {
		if _, err := m.Delete(context.Background(), name); !errors.Is(err, engine.ErrBadModelName) && !errors.Is(err, engine.ErrNoSuchModel) {
			t.Errorf("%q: %v", name, err)
		}
	}
	if err := os.Symlink(outside, filepath.Join(dir, "link.gguf")); err == nil {
		if _, err := m.Delete(context.Background(), "link.gguf"); !errors.Is(err, engine.ErrNoSuchModel) {
			t.Errorf("a link isn't a model: %v", err)
		}
	}
	for _, p := range []string{keep, outside} {
		if _, err := os.Stat(p); err != nil {
			t.Errorf("%s must stay: %v", p, err)
		}
	}
}
