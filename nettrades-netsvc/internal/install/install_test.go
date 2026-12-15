package install

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"
)

func mkBundle(t *testing.T) string {
	src := filepath.Join(t.TempDir(), "bundle")
	os.MkdirAll(filepath.Join(src, "amd64"), 0o755)
	os.WriteFile(filepath.Join(src, "nettrades-netsvc"), []byte("daemon"), 0o755)
	os.WriteFile(filepath.Join(src, "llama-server"), []byte("llama"), 0o755)
	os.WriteFile(filepath.Join(src, "libllama.so.1.1.1"), []byte("lib"), 0o644)
	os.WriteFile(filepath.Join(src, "amd64", "wireguard.dll"), []byte("dll"), 0o644)
	if runtime.GOOS != "windows" {
		os.Symlink("libllama.so.1.1.1", filepath.Join(src, "libllama.so.1"))
		os.Symlink("libllama.so.1", filepath.Join(src, "libllama.so"))
	}
	return src
}

func TestBinDir(t *testing.T) {
	cases := []struct{ goos, home, xdg, pf, want string }{
		{"linux", "/home/a", "", "", filepath.Join("/home/a", ".local", "share", "nettrades-node", "bin")},
		{"linux", "/home/a", "/data", "", filepath.Join("/data", "nettrades-node", "bin")},
		{"darwin", "/Users/a", "", "", filepath.Join("/Users/a", "Library", "Application Support", "NETTRADES", "node", "bin")},
		{"windows", "", "", `C:\Program Files`, filepath.Join(`C:\Program Files`, "NETTRADES", "Node")},
	}
	for _, c := range cases {
		got, err := BinDir(c.goos, c.home, c.xdg, c.pf)
		if err != nil || got != c.want {
			t.Errorf("%s: got %q %v want %q", c.goos, got, err, c.want)
		}
	}
	if _, err := BinDir("windows", "", "", ""); err == nil {
		t.Error("missing ProgramFiles must be an error")
	}
}

func TestBundleCopiesFilesSymlinksAndVersion(t *testing.T) {
	src := mkBundle(t)
	dst := filepath.Join(t.TempDir(), "stable", "bin")
	if err := Bundle(src, dst, "1.2.3"); err != nil {
		t.Fatal(err)
	}
	if b, _ := os.ReadFile(filepath.Join(dst, "amd64", "wireguard.dll")); string(b) != "dll" {
		t.Error("subdirectory not copied")
	}
	if fi, _ := os.Stat(filepath.Join(dst, "llama-server")); runtime.GOOS != "windows" && fi.Mode().Perm()&0o100 == 0 {
		t.Error("executable bit lost")
	}
	if runtime.GOOS != "windows" {
		if l, err := os.Readlink(filepath.Join(dst, "libllama.so")); err != nil || l != "libllama.so.1" {
			t.Errorf("symlink not preserved: %q %v", l, err)
		}
		if b, _ := os.ReadFile(filepath.Join(dst, "libllama.so")); string(b) != "lib" {
			t.Error("symlink chain does not resolve inside the install")
		}
	}
	if v := InstalledVersion(dst); v != "1.2.3" {
		t.Errorf("version %q", v)
	}
}

func TestUpdateSwapsAndLeavesNoTemp(t *testing.T) {
	src := mkBundle(t)
	root := t.TempDir()
	dst := filepath.Join(root, "bin")
	if err := Bundle(src, dst, "1"); err != nil {
		t.Fatal(err)
	}
	os.WriteFile(filepath.Join(src, "llama-server"), []byte("llama v2"), 0o755)
	os.Remove(filepath.Join(src, "amd64", "wireguard.dll"))
	if err := Bundle(src, dst, "2"); err != nil {
		t.Fatal(err)
	}
	if b, _ := os.ReadFile(filepath.Join(dst, "llama-server")); string(b) != "llama v2" {
		t.Error("update did not replace files")
	}
	if _, err := os.Stat(filepath.Join(dst, "amd64", "wireguard.dll")); !os.IsNotExist(err) {
		t.Error("files removed from the bundle must not linger after an update")
	}
	ents, _ := os.ReadDir(root)
	if len(ents) != 1 || InstalledVersion(dst) != "2" {
		t.Errorf("want only bin/ at version 2, got %v %q", ents, InstalledVersion(dst))
	}
}

func TestBundleRefusesEscapingSymlinks(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("symlink creation needs a privilege on Windows")
	}
	for _, target := range []string{"/etc/passwd", "../outside"} {
		src := mkBundle(t)
		os.Symlink(target, filepath.Join(src, "evil"))
		dst := filepath.Join(t.TempDir(), "bin")
		if err := Bundle(src, dst, "1"); err == nil {
			t.Errorf("symlink to %s must be refused", target)
		}
		if _, err := os.Stat(dst); !os.IsNotExist(err) {
			t.Errorf("a refused bundle must not be installed (%s)", target)
		}
	}
}

func TestBundleIntoItselfRefused(t *testing.T) {
	src := mkBundle(t)
	if err := Bundle(src, filepath.Join(src, "inner"), "1"); err == nil {
		t.Error("installing into a subdirectory of the bundle must be refused")
	}
	if err := Bundle(src, src, "1"); err != nil {
		t.Errorf("same directory is a no-op, got %v", err)
	}
}
