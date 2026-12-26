package main

// The NODE installs as easily as any other desktop program (ADR-025,
// ADR-052): one installer, nothing else first. These tests keep it so.
//
//   - TestNodeRunsOnAnEmptyComputer builds the real program and starts it the
//     way a first start does, on a computer where no other program is found:
//     no Docker, no WSL, no Python, no shell. A model must load and answer.
//   - TestNodeStartsNoOtherPlatform reads the source: no part of the NODE may
//     start one of those programs, not even when it happens to be there: the
//     NODE would then do more on one computer than on another.
//
// When one of them fails, the NODE has got harder to install. Change the new
// code, not the test: what needs Docker belongs to the Coordinator.

import (
	"encoding/json"
	"go/ast"
	"go/parser"
	"go/token"
	"io"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestNodeRunsOnAnEmptyComputer(t *testing.T) {
	program := filepath.Join(t.TempDir(), "nettrades-node")
	if runtime.GOOS == "windows" {
		program += ".exe"
	}
	build := exec.Command("go", "build", "-o", program, ".")
	// Without cgo, as it is released: no library of the system is needed.
	build.Env = append(os.Environ(), "CGO_ENABLED=0")
	if b, err := build.CombinedOutput(); err != nil {
		t.Fatalf("building the NODE program: %v\n%s", err, b)
	}

	home, nothing := t.TempDir(), t.TempDir()
	data := filepath.Join(home, "data")
	if err := os.MkdirAll(filepath.Join(data, "models"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(data, "models", "small.gguf"), []byte("GGUF"), 0o644); err != nil {
		t.Fatal(err)
	}
	engine, err := filepath.Abs(os.Args[0]) // the stand-in engine of TestMain
	if err != nil {
		t.Fatal(err)
	}

	// The whole environment: a home folder, and a PATH with nothing in it.
	node := exec.Command(program, "run", "--addr", "127.0.0.1:0", "--data-dir", data, "--server-bin", engine,
		"--token-file", filepath.Join(home, "token"))
	node.Env = []string{"PATH=" + nothing, "HOME=" + home, "USERPROFILE=" + home, "LOCALAPPDATA=" + home, "TMPDIR=" + home,
		"TEMP=" + home, "TMP=" + home, "NT_FAKE_LLAMA=1"}
	if root := os.Getenv("SystemRoot"); root != "" { // Windows can't open a socket without it
		node.Env = append(node.Env, "SystemRoot="+root)
	}
	// No keyboard either: a question would end the start.
	node.Stdin = nil
	out, logs := &lockedBuf{}, &lockedBuf{}
	node.Stdout, node.Stderr = out, logs
	if err := node.Start(); err != nil {
		t.Fatal(err)
	}
	ended := make(chan error, 1)
	go func() { ended <- node.Wait() }()
	t.Cleanup(func() {
		if t.Failed() {
			t.Logf("the NODE's log:\n%s", logs.String())
		}
	})
	stopped := false
	defer func() {
		if !stopped {
			_ = node.Process.Kill()
			<-ended
		}
	}()

	base := "http://" + waitListening(t, out)
	tok, err := os.ReadFile(filepath.Join(home, "token"))
	if err != nil {
		t.Fatal(err)
	}
	ask := func(method, path, body string) (int, string) {
		t.Helper()
		req, err := http.NewRequest(method, base+path, strings.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Authorization", "Bearer "+strings.TrimSpace(string(tok)))
		client := http.Client{Timeout: 20 * time.Second}
		resp, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		b, _ := io.ReadAll(resp.Body)
		return resp.StatusCode, string(b)
	}

	// It works alone: no Coordinator, and nothing leaves the computer.
	code, health := ask("GET", "/health", "")
	var h struct {
		Coordinator struct {
			Enrolled bool   `json:"enrolled"`
			Mode     string `json:"operational_mode"`
		} `json:"coordinator"`
	}
	if code != 200 || json.Unmarshal([]byte(health), &h) != nil || h.Coordinator.Enrolled || h.Coordinator.Mode != "sovereign" {
		t.Fatalf("a NODE alone: %d %s", code, health)
	}
	if code, b := ask("POST", "/v1/chat/completions", `{"model":"small.gguf","messages":[{"role":"user","content":"Hello"}]}`); code != 200 || !strings.Contains(b, "small.gguf") {
		t.Fatalf("a chat: %d %s", code, b)
	}

	ask("POST", "/v1/shutdown", "")
	select {
	case err := <-ended:
		stopped = true
		if err != nil {
			t.Errorf("the NODE ended with %v", err)
		}
	case <-time.After(30 * time.Second):
		t.Error("the NODE didn't end")
	}
}

// otherPlatforms are programs that a person would have to install first.
var otherPlatforms = map[string]bool{
	"docker": true, "docker-compose": true, "podman": true, "nerdctl": true, "kubectl": true, "wsl": true,
	"python": true, "python3": true, "pip": true, "npm": true, "npx": true, "git": true,
	"bash": true, "sh": true, "curl": true, "wget": true, "psql": true, "java": true,
}

func TestNodeStartsNoOtherPlatform(t *testing.T) {
	read := 0
	err := filepath.WalkDir(".", func(path string, e fs.DirEntry, err error) error {
		if err != nil || e.IsDir() || !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
			return err
		}
		read++
		files := token.NewFileSet()
		file, err := parser.ParseFile(files, path, nil, 0)
		if err != nil {
			return err
		}
		ast.Inspect(file, func(n ast.Node) bool {
			// Every text, not only those in exec.Command: the name of a
			// program is often passed on through a function of our own.
			// With a folder it counts when that is a folder of programs;
			// /usr/lib/wsl holds the driver's libraries.
			text, ok := n.(*ast.BasicLit)
			if !ok || text.Kind != token.STRING {
				return true
			}
			name, err := strconv.Unquote(text.Value)
			if err != nil {
				return true
			}
			name = strings.ToLower(name)
			if cut := strings.LastIndexAny(name, `/\`); cut >= 0 {
				if !strings.HasSuffix(name[:cut], "bin") && !strings.HasSuffix(name[:cut], "system32") {
					return true
				}
				name = name[cut+1:]
			}
			if otherPlatforms[strings.TrimSuffix(name, ".exe")] {
				t.Errorf("%s names the program %q: a person would have to install it before the NODE works", files.Position(text.Pos()), name)
			}
			return true
		})
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if read < 40 {
		t.Fatalf("only %d source files were read: this test no longer sees the NODE's code", read)
	}
}
