package logfile

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestRotationKeepsBoundedFiles(t *testing.T) {
	dir := t.TempDir()
	p := filepath.Join(dir, "logs", "node.log")
	w, err := Open(p, 100, 2)
	if err != nil {
		t.Fatal(err)
	}
	line := strings.Repeat("x", 39) + "\n" // 40 bytes
	for i := 0; i < 20; i++ {
		if _, err := w.Write([]byte(line)); err != nil {
			t.Fatal(err)
		}
	}
	w.Close()
	ents, _ := os.ReadDir(filepath.Dir(p))
	if len(ents) != 3 {
		t.Fatalf("want node.log + 2 rotations, got %v", ents)
	}
	for _, e := range ents {
		fi, _ := e.Info()
		if fi.Size() > 100 {
			t.Errorf("%s is %d bytes, over the limit", e.Name(), fi.Size())
		}
	}
	if _, err := os.Stat(p + ".3"); !os.IsNotExist(err) {
		t.Error("files beyond Keep must be deleted")
	}
}

func TestAppendsAcrossOpens(t *testing.T) {
	p := filepath.Join(t.TempDir(), "a.log")
	w, _ := Open(p, 1000, 2)
	w.Write([]byte("one\n"))
	w.Close()
	w, _ = Open(p, 1000, 2)
	w.Write([]byte("two\n"))
	w.Close()
	b, _ := os.ReadFile(p)
	if string(b) != "one\ntwo\n" {
		t.Errorf("got %q", b)
	}
}
