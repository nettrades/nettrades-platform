package fileuse

import (
	"os"
	"path/filepath"
	"testing"
	"time"

	"golang.org/x/sys/windows"
)

// hold opens path the way a program does that lets others read only.
func hold(t *testing.T, path string) windows.Handle {
	t.Helper()
	p, err := windows.UTF16PtrFromString(path)
	if err != nil {
		t.Fatal(err)
	}
	h, err := windows.CreateFile(p, windows.GENERIC_READ, windows.FILE_SHARE_READ, nil, windows.OPEN_EXISTING, 0, 0)
	if err != nil {
		t.Fatal(err)
	}
	return h
}

func TestRetryWaitsForAProgramThatHasTheFileOpen(t *testing.T) {
	dir := t.TempDir()
	path, next := filepath.Join(dir, "a"), filepath.Join(dir, "b")
	root, err := os.OpenRoot(dir)
	if err != nil {
		t.Fatal(err)
	}
	defer root.Close()
	for name, op := range map[string]func() error{
		"delete":  func() error { return os.Remove(path) },
		"rename":  func() error { return os.Rename(path, next) },
		"replace": func() error { return os.Rename(next, path) },
		// The same through the directory (os.Root), as downloads do it.
		"delete in a directory":  func() error { return root.Remove("a") },
		"rename in a directory":  func() error { return root.Rename("a", "b") },
		"replace in a directory": func() error { return root.Rename("b", "a") },
	} {
		t.Run(name, func(t *testing.T) {
			for _, f := range []string{path, next} {
				if err := os.WriteFile(f, []byte("x"), 0o644); err != nil {
					t.Fatal(err)
				}
			}
			h := hold(t, path)
			if err := op(); err == nil || !InUse(err) {
				t.Fatalf("while it is open: %v", err)
			}
			time.AfterFunc(150*time.Millisecond, func() { windows.CloseHandle(h) })
			if err := Retry(op); err != nil {
				t.Fatalf("after it was closed: %v", err)
			}
		})
	}
}
