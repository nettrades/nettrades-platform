// Package pythontest gets python.zip for the tests, from where the
// installation gets it (launcher/node-runtime.lock.json). It is kept in the
// folder .cache of the repository. It also builds the program that runs the
// code.
package pythontest

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"runtime"
	"sync"
	"testing"
	"time"
)

// Program is nettrades-node, built as people get it. The tests start it, not
// themselves: a test program that looks for races (go test -race) runs Python
// many times slower than the NODE does, and then its time is over before the
// code has begun. Clean deletes it.
func Program(t testing.TB) string {
	t.Helper()
	file, err := program()
	if err != nil {
		t.Fatal(err)
	}
	return file
}

var built string // the folder with the program

var program = sync.OnceValues(func() (string, error) {
	var err error
	if built, err = os.MkdirTemp("", "nettrades-node-"); err != nil {
		return "", err
	}
	file := filepath.Join(built, "nettrades-node")
	if runtime.GOOS == "windows" {
		file += ".exe"
	}
	_, here, _, _ := runtime.Caller(0)
	build := exec.Command("go", "build", "-o", file, ".")
	build.Dir = filepath.Join(filepath.Dir(here), "..", "..", "..")
	build.Env = append(os.Environ(), "CGO_ENABLED=0")
	if said, err := build.CombinedOutput(); err != nil {
		return "", fmt.Errorf("building nettrades-node: %w\n%s", err, said)
	}
	return file, nil
})

// Clean is for the end of a TestMain.
func Clean() {
	if built != "" {
		_ = os.RemoveAll(built)
	}
}

// Zip is the path of python.zip.
func Zip(t testing.TB) string {
	t.Helper()
	_, here, _, _ := runtime.Caller(0)
	repository := filepath.Join(filepath.Dir(here), "..", "..", "..", "..")
	b, err := os.ReadFile(filepath.Join(repository, "launcher", "node-runtime.lock.json"))
	if err != nil {
		t.Fatal(err)
	}
	var lock struct{ Python struct{ URL, SHA256 string } }
	if err := json.Unmarshal(b, &lock); err != nil {
		t.Fatal(err)
	}
	right := func(b []byte) bool { sum := sha256.Sum256(b); return hex.EncodeToString(sum[:]) == lock.Python.SHA256 }
	folder := filepath.Join(repository, ".cache", "llama")
	file := filepath.Join(folder, path.Base(lock.Python.URL))
	if b, err := os.ReadFile(file); err == nil && right(b) {
		return file
	}
	var last error
	for try := range 3 {
		time.Sleep(time.Duration(try) * 2 * time.Second)
		if b, last = get(lock.Python.URL); last == nil && right(b) {
			break
		}
	}
	if last != nil || !right(b) {
		t.Fatalf("Python couldn't be downloaded from %s: %v", lock.Python.URL, last)
	}
	// Tests of several packages do this at the same time.
	if err := os.MkdirAll(folder, 0o755); err != nil {
		t.Fatal(err)
	}
	f, err := os.CreateTemp(folder, "python-")
	if err != nil {
		t.Fatal(err)
	}
	_, err = f.Write(b)
	if closed := f.Close(); err != nil || closed != nil {
		t.Fatal(err, closed)
	}
	if err := os.Rename(f.Name(), file); err != nil {
		_ = os.Remove(f.Name())
		if b, again := os.ReadFile(file); again != nil || !right(b) {
			t.Fatal(err)
		}
	}
	return file
}

func get(url string) ([]byte, error) {
	r, err := (&http.Client{Timeout: 2 * time.Minute}).Get(url)
	if err != nil {
		return nil, err
	}
	defer r.Body.Close()
	return io.ReadAll(io.LimitReader(r.Body, 100<<20))
}
