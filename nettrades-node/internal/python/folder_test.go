package python

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"

	"github.com/tetratelabs/wazero/experimental/sys"
)

// Without the code and without the rights of the system: the folder alone
// keeps every name inside.
func TestTheFolderIsClosed(t *testing.T) {
	above := t.TempDir()
	if err := os.WriteFile(filepath.Join(above, "secret.txt"), []byte("SECRET"), 0o644); err != nil {
		t.Fatal(err)
	}
	work := filepath.Join(above, "work")
	if err := os.Mkdir(work, 0o700); err != nil {
		t.Fatal(err)
	}
	f := folderOf(work)
	out := []string{"../secret.txt", "..", "a/../../secret.txt", "/etc/passwd", `..\secret.txt`, `a\..\..\secret.txt`, `\\localhost\c$`, filepath.Join(above, "secret.txt")}
	if runtime.GOOS == "windows" {
		out = append(out, "C:secret.txt", "C:/", "NUL", "a.txt:hidden")
	}
	for _, name := range out {
		_, open := f.OpenFile(name, sys.O_RDONLY, 0)
		_, lstat := f.Lstat(name)
		_, stat := f.Stat(name)
		for i, got := range []sys.Errno{open, lstat, stat, f.Mkdir(name, 0o700), f.Rmdir(name), f.Unlink(name), f.Utimens(name, 0, 0), f.Rename(name, "a"), f.Rename(".", name)} {
			if got != sys.ENOENT {
				t.Errorf("%s, %d: %v", name, i, got)
			}
		}
	}
	for _, got := range []sys.Errno{f.Symlink("../secret.txt", "x"), f.Link("../secret.txt", "x")} {
		if got == 0 {
			t.Error("a link was made")
		}
	}
	if in, err := os.ReadDir(work); err != nil || len(in) != 0 {
		t.Error("something was made: ", in, err)
	}
	file, errno := f.OpenFile("a.txt", sys.O_CREAT|sys.O_WRONLY, 0o600)
	if errno != 0 {
		t.Fatal(errno)
	}
	file.Close()
	if _, errno := f.Stat("a.txt"); errno != 0 || f.Mkdir("b", 0o700) != 0 || f.Rename("a.txt", "b/c.txt") != 0 || f.Unlink("b/c.txt") != 0 || f.Rmdir("b") != 0 {
		t.Error("what is inside isn't possible")
	}
}
