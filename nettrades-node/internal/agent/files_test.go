package agent

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

// put writes files into a new folder. "/" in a name makes folders.
func put(t *testing.T, files map[string]string) Folder {
	t.Helper()
	dir, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	for name, text := range files {
		p := filepath.Join(dir, filepath.FromSlash(name))
		if err := os.MkdirAll(filepath.Dir(p), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	return Folder{Name: "work", Path: dir}
}

func use(t *testing.T, tool string, f Folder, arguments map[string]any) (string, error) {
	t.Helper()
	raw, err := json.Marshal(arguments)
	if err != nil {
		t.Fatal(err)
	}
	for _, x := range Tools {
		if x.Name == tool {
			return x.run(context.Background(), []Folder{f}, raw)
		}
	}
	t.Fatalf("no tool %s", tool)
	return "", nil
}

func TestListing(t *testing.T) {
	f := put(t, map[string]string{"a.txt": "one", "sub/b.txt": "two", ".env": "KEY=1", ".git/config": "x"})
	for _, c := range []struct{ path, want string }{{"", "work/\n"}, {".", "work/\n"}, {"work/sub", "b.txt (3 bytes, "}, {"/work/sub/", "b.txt (3 bytes, "}, {`work\sub`, "b.txt"}} {
		if out, err := use(t, "list_files", f, map[string]any{"path": c.path}); err != nil || !strings.HasPrefix(out, c.want) {
			t.Errorf("%q: %q %v", c.path, out, err)
		}
	}
	out, err := use(t, "list_files", f, map[string]any{"path": "work"})
	if err != nil || !strings.Contains(out, "a.txt") || !strings.Contains(out, "sub/") || strings.Contains(out, ".env") || strings.Contains(out, ".git") {
		t.Errorf("%q %v", out, err)
	}
	many := map[string]string{}
	for i := range maxEntries + 1 {
		many[fmt.Sprintf("%04d", i)] = ""
	}
	if out, _ := use(t, "list_files", put(t, many), map[string]any{"path": "work"}); strings.Count(out, "\n") != maxEntries+1 || !strings.Contains(out, "There are more") {
		t.Errorf("%d lines", strings.Count(out, "\n"))
	}
}

// Nothing outside the chosen folder is read, also not through a link.
func TestNothingOutside(t *testing.T) {
	secret := put(t, map[string]string{"secret.txt": "needle outside"})
	f := put(t, map[string]string{"in.txt": "inside", ".env": "needle hidden", "dir/.ssh/key": "needle hidden"})
	paths := []string{"../secret.txt", "work/../../x", "work/..", "work/dir/../../in.txt", "work/.env", "work/dir/.ssh/key", "work//in.txt",
		"other/in.txt", secret.Path + "/secret.txt", "/etc/passwd", "work/./in.txt", "C:\\Windows\\win.ini", "work/C:/x", "work/in.txt\x00", "work/nothing.txt"}
	if runtime.GOOS != "windows" { // a link needs special rights there
		for name, to := range map[string]string{"file.txt": secret.Path + "/secret.txt", "folder": secret.Path, "hidden.txt": f.Path + "/.env", "dir/up": "../.."} {
			if err := os.Symlink(to, filepath.Join(f.Path, name)); err != nil {
				t.Fatal(err)
			}
		}
		paths = append(paths, "work/file.txt", "work/folder/secret.txt", "work/hidden.txt", "work/dir/up/.env", "work/folder")
	}
	if runtime.GOOS == "windows" { // but a junction doesn't
		if out, err := exec.Command("cmd", "/c", "mklink", "/J", filepath.Join(f.Path, "folder"), secret.Path).CombinedOutput(); err != nil {
			t.Fatalf("%v: %s", err, out)
		}
		paths = append(paths, "work/folder/secret.txt", "work/folder")
	}
	for _, p := range paths {
		if out, err := use(t, "read_file", f, map[string]any{"path": p}); err == nil {
			t.Errorf("read %q: %q", p, out)
		}
		if out, err := use(t, "search_files", f, map[string]any{"path": p, "text": "e"}); err == nil {
			t.Errorf("searched %q: %q", p, out)
		}
		if out, err := use(t, "list_files", f, map[string]any{"path": p}); err == nil {
			t.Errorf("listed %q: %q", p, out)
		}
	}
	out, err := use(t, "search_files", f, map[string]any{"text": "needle"})
	if err != nil || !strings.HasPrefix(out, "Nothing found. 1 files") {
		t.Errorf("%q %v", out, err)
	}
	if out, _ := use(t, "list_files", f, map[string]any{"path": "work"}); strings.Contains(out, "file.txt") || strings.Contains(out, "folder") {
		t.Errorf("a link is listed: %q", out)
	}
	if out, err := use(t, "read_file", f, map[string]any{"path": "work/in.txt"}); err != nil || out != "inside\n" {
		t.Errorf("%q %v", out, err)
	}
}

// A chosen folder that somebody replaces by a link isn't opened any more.
func TestTheFolderBecameALink(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Log("a link needs special rights on Windows")
		return
	}
	other := put(t, map[string]string{"a.txt": "outside"})
	f := put(t, map[string]string{"a.txt": "inside"})
	if err := os.RemoveAll(f.Path); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(other.Path, f.Path); err != nil {
		t.Fatal(err)
	}
	if out, err := use(t, "read_file", f, map[string]any{"path": "work/a.txt"}); err == nil {
		t.Errorf("%q", out)
	}
}

func TestReadingInParts(t *testing.T) {
	line := strings.Repeat("ä", 50)
	f := put(t, map[string]string{"long.txt": strings.Repeat(line+"\r\n", 1000), "one.txt": strings.Repeat("ä", maxAnswer)})
	read, from := 0, 1
	for part := 0; ; part++ {
		out, err := use(t, "read_file", f, map[string]any{"path": "work/long.txt", "from_line": from})
		if err != nil || len(out) > maxAnswer+100 {
			t.Fatalf("part %d: %d bytes, %v", part, len(out), err)
		}
		read += strings.Count(out, line+"\n")
		var of int
		if _, err := fmt.Sscanf(out[strings.LastIndex(out, "\n")+1:], "[There is more: go on with from_line %d of %d.]", &from, &of); err != nil {
			break
		}
	}
	if read != 1000 {
		t.Errorf("%d lines", read)
	}
	if out, err := use(t, "read_file", f, map[string]any{"path": "work/one.txt"}); err != nil || !strings.HasSuffix(out, "ä…\n") {
		t.Errorf("one long line: %d bytes, %v", len(out), err)
	}
	if _, err := use(t, "read_file", f, map[string]any{"path": "work/long.txt", "from_line": 5000}); err == nil {
		t.Error("after the end")
	}
}

func TestKindsOfText(t *testing.T) {
	for name, c := range map[string]struct{ in, want string }{
		"UTF-8 with a mark":  {"\xef\xbb\xbfgrün", "grün"},
		"UTF-16 of Windows":  {"\xff\xfeg\x00r\x00\xfc\x00n\x00", "grün"},
		"the other UTF-16":   {"\xfe\xff\x00g\x00r\x00\xfc\x00n", "grün"},
		"an old Windows one": {"gr\xfcn", "grün"},
	} {
		if out, err := asText([]byte(c.in)); err != nil || out != c.want {
			t.Errorf("%s: %q %v", name, out, err)
		}
	}
	f := put(t, map[string]string{"p.png": "\x89PNG\x00\x00"})
	if _, err := use(t, "read_file", f, map[string]any{"path": "work/p.png"}); err == nil || !strings.Contains(err.Error(), "isn't a text file") {
		t.Errorf("a picture: %v", err)
	}
}

func TestSearching(t *testing.T) {
	f := put(t, map[string]string{"a.txt": "first\nThe Budget is 10\n", "Budget 2026/x.txt": "nothing", "big.txt": strings.Repeat("budget ", maxSearchable/7+1),
		"wide.txt": strings.Repeat("x", 5000) + "BUDGET" + strings.Repeat("y", 5000)})
	out, err := use(t, "search_files", f, map[string]any{"text": " budget "})
	if err != nil || !strings.Contains(out, "work/a.txt, line 2: The Budget is 10\n") || !strings.Contains(out, "work/Budget 2026/\n") ||
		!strings.Contains(out, "[1 files are too large to look into.]") || !strings.Contains(out, "BUDGETyy") || len(out) > 1000 {
		t.Errorf("%q %v", out, err)
	}
	if out, err := use(t, "search_files", put(t, map[string]string{"m.txt": strings.Repeat("hit\n", maxHits+5)}), map[string]any{"text": "hit"}); err != nil ||
		strings.Count(out, "line ") != maxHits || !strings.Contains(out, "Not everything was looked at") {
		t.Errorf("%q %v", out, err)
	}
	for _, bad := range []map[string]any{{"text": " "}, {}, {"text": "x", "other": 1}, {"text": 5}} {
		if _, err := use(t, "search_files", f, bad); err == nil {
			t.Errorf("%v was taken", bad)
		}
	}
	stopped, stop := context.WithCancel(context.Background())
	stop()
	if out, _ := searchFiles(stopped, []Folder{f}, json.RawMessage(`{"text":"budget"}`)); !strings.Contains(out, "it took too long") {
		t.Errorf("%q", out)
	}
}
