package coordlink

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

func TestIdentityIsMadeOnceAndKept(t *testing.T) {
	dir := t.TempDir()
	a, err := LoadOrCreateIdentity(dir)
	if err != nil {
		t.Fatal(err)
	}
	if !a.Created {
		t.Fatal("the first start makes a key")
	}
	b, err := LoadOrCreateIdentity(dir)
	if err != nil {
		t.Fatal(err)
	}
	if b.Created || !bytes.Equal(a.Key, b.Key) {
		t.Fatal("the key must be kept across restarts")
	}
	if !isWindows {
		fi, err := os.Stat(filepath.Join(dir, identityFile))
		if err != nil || fi.Mode().Perm() != 0o600 {
			t.Fatalf("identity file: %v %v", fi, err)
		}
	}
}

func TestCorruptIdentityIsReplacedAndSaysSo(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, identityFile), []byte("garbage\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	id, err := LoadOrCreateIdentity(dir)
	if err != nil {
		t.Fatal(err)
	}
	if !id.Created || !id.Replaced {
		t.Fatalf("a corrupt key is replaced, and the caller is told (it needs a new enrolment): %+v", id)
	}
}
