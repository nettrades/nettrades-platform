package main

import (
	"bufio"
	"context"
	"encoding/json"
	"flag"
	"io"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
)

// The daemon test spawns this test binary as a fake llama-server, the same
// technique os/exec's own tests use. NT_FAKE_LLAMA switches TestMain into it.
func TestMain(m *testing.M) {
	if os.Getenv("NT_FAKE_LLAMA") != "" {
		fs := flag.NewFlagSet("llama", flag.ExitOnError)
		model := fs.String("model", "", "")
		host := fs.String("host", "", "")
		port := fs.String("port", "", "")
		fs.String("alias", "", "")
		fs.Parse(os.Args[1:])
		mux := http.NewServeMux()
		mux.HandleFunc("/health", func(w http.ResponseWriter, _ *http.Request) { io.WriteString(w, `{"status":"ok"}`) })
		mux.HandleFunc("/v1/chat/completions", func(w http.ResponseWriter, _ *http.Request) {
			json.NewEncoder(w).Encode(map[string]string{"model_file": filepath.Base(*model)})
		})
		srv := &http.Server{Addr: *host + ":" + *port, Handler: mux}
		go func() {
			c := make(chan os.Signal, 1)
			signal.Notify(c, syscall.SIGTERM, os.Interrupt)
			<-c
			srv.Close()
		}()
		srv.ListenAndServe()
		os.Exit(0)
	}
	os.Exit(m.Run())
}

type fakeGPU struct{}

func (fakeGPU) Name() string { return "fake" }
func (fakeGPU) Query(context.Context) ([]gpu.Info, error) {
	return []gpu.Info{{Vendor: "nvidia", Name: "Test GPU", VRAMTotalMiB: 8192, VRAMFreeMiB: 8000}}, nil
}

type lockedBuf struct {
	mu sync.Mutex
	b  strings.Builder
}

func (l *lockedBuf) Write(p []byte) (int, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.b.Write(p)
}
func (l *lockedBuf) String() string { l.mu.Lock(); defer l.mu.Unlock(); return l.b.String() }

func TestParseRunArgsDefaults(t *testing.T) {
	o, err := parseRunArgs(nil)
	if err != nil {
		t.Fatal(err)
	}
	if o.Addr != "127.0.0.1:47800" || o.DataDir == "" || o.ServerBin == "" {
		t.Errorf("%+v", o)
	}
	if strings.Join(o.LlamaArgs, " ") != "-ngl 99" {
		t.Errorf("default llama args = %v", o.LlamaArgs)
	}
	o, _ = parseRunArgs([]string{"--llama-arg=-c", "--llama-arg=4096"})
	if strings.Join(o.LlamaArgs, " ") != "-c 4096" {
		t.Errorf("explicit llama args = %v", o.LlamaArgs)
	}
	if _, err := parseRunArgs([]string{"stray"}); err == nil {
		t.Error("stray positional argument must be an error")
	}
	if _, err := parseRunArgs([]string{"--nope"}); err == nil {
		t.Error("unknown flag must be an error")
	}
}

func TestDaemonRefusesNonLoopbackAddr(t *testing.T) {
	dir := t.TempDir()
	err := runDaemon(context.Background(), options{
		Addr: "0.0.0.0:0", DataDir: dir, TokenFile: filepath.Join(dir, "tok"),
		Providers: []gpu.Provider{fakeGPU{}}, Logf: t.Logf, Stdout: io.Discard,
	})
	if err == nil || !strings.Contains(err.Error(), "loopback") {
		t.Fatalf("daemon must refuse 0.0.0.0, got %v", err)
	}
}

// HTTP API smoke test: the whole daemon, in process, with a fake llama-server.
func TestDaemonAPISmoke(t *testing.T) {
	dir := t.TempDir()
	tokFile := filepath.Join(dir, "tok")
	out := &lockedBuf{}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() {
		done <- runDaemon(ctx, options{
			Addr: "127.0.0.1:0", DataDir: dir, TokenFile: tokFile, ServerBin: os.Args[0],
			ExtraEnv: []string{"NT_FAKE_LLAMA=1"}, Providers: []gpu.Provider{fakeGPU{}},
			Logf: t.Logf, Stdout: out,
		})
	}()

	// The daemon announces its address on stdout.
	var addr, backend string
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) && addr == "" {
		sc := bufio.NewScanner(strings.NewReader(out.String()))
		if sc.Scan() {
			var ev map[string]string
			if json.Unmarshal([]byte(sc.Text()), &ev) == nil && ev["event"] == "listening" {
				addr, backend = ev["addr"], ev["token_backend"]
			}
		}
		time.Sleep(10 * time.Millisecond)
	}
	if addr == "" {
		t.Fatal("daemon never announced its address")
	}
	if backend != "file" {
		t.Errorf("token backend %q", backend)
	}
	if strings.Contains(out.String(), "token\":") {
		t.Error("the token must never be printed")
	}
	tokB, err := os.ReadFile(tokFile)
	if err != nil {
		t.Fatal(err)
	}
	tok := strings.TrimSpace(string(tokB))
	base := "http://" + addr

	get := func(path, method, body string, authed bool) (int, string) {
		req, _ := http.NewRequest(method, base+path, strings.NewReader(body))
		if authed {
			req.Header.Set("Authorization", "Bearer "+tok)
		}
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		b, _ := io.ReadAll(resp.Body)
		return resp.StatusCode, string(b)
	}

	if c, b := get("/health", "GET", "", false); c != 200 || !strings.Contains(b, `"status":"ok"`) {
		t.Fatalf("health: %d %s", c, b)
	}
	if c, _ := get("/v1/gpus", "GET", "", false); c != 401 {
		t.Errorf("gpus without token: %d", c)
	}
	if c, b := get("/v1/gpus", "GET", "", true); c != 200 || !strings.Contains(b, "Test GPU") {
		t.Errorf("gpus: %d %s", c, b)
	}
	if c, b := get("/v1/models", "GET", "", true); c != 200 || !strings.Contains(b, `"data":[]`) {
		t.Errorf("empty models: %d %s", c, b)
	}
	os.WriteFile(filepath.Join(dir, "models", "tiny.gguf"), []byte("x"), 0o644)
	if c, b := get("/v1/models", "GET", "", true); c != 200 || !strings.Contains(b, "tiny.gguf") {
		t.Errorf("models: %d %s", c, b)
	}
	if c, b := get("/v1/chat/completions", "POST", `{"model":"tiny.gguf","messages":[]}`, true); c != 200 || !strings.Contains(b, `"model_file":"tiny.gguf"`) {
		t.Errorf("chat: %d %s", c, b)
	}
	if c, _ := get("/v1/chat/completions", "POST", `{"model":"missing.gguf"}`, true); c != 404 {
		t.Errorf("missing model: %d", c)
	}
	var pid int
	{
		_, b := get("/health", "GET", "", false)
		var h struct {
			Engine struct{ PID int } `json:"engine"`
		}
		json.Unmarshal([]byte(b), &h)
		pid = h.Engine.PID
		if pid == 0 {
			t.Errorf("health should show llama-server pid: %s", b)
		}
	}

	if c, _ := get("/v1/shutdown", "POST", "", true); c != 202 {
		t.Fatalf("shutdown: %d", c)
	}
	select {
	case err := <-done:
		if err != nil {
			t.Errorf("runDaemon returned %v", err)
		}
	case <-time.After(20 * time.Second):
		t.Fatal("daemon did not exit after /v1/shutdown")
	}
	if p, err := os.FindProcess(pid); err == nil && p.Signal(syscall.Signal(0)) == nil {
		t.Errorf("llama-server pid %d still alive after daemon exit", pid)
	}
	if _, err := http.Get(base + "/health"); err == nil {
		t.Error("API still answering after shutdown")
	}
}

func TestDaemonContextCancelStopsEverything(t *testing.T) {
	dir := t.TempDir()
	ctx, cancel := context.WithCancel(context.Background())
	out := &lockedBuf{}
	done := make(chan error, 1)
	go func() {
		done <- runDaemon(ctx, options{
			Addr: "127.0.0.1:0", DataDir: dir, TokenFile: filepath.Join(dir, "tok"),
			ServerBin: os.Args[0], ExtraEnv: []string{"NT_FAKE_LLAMA=1"},
			Providers: []gpu.Provider{fakeGPU{}}, Logf: t.Logf, Stdout: out,
		})
	}()
	for i := 0; i < 500 && out.String() == ""; i++ {
		time.Sleep(10 * time.Millisecond)
	}
	cancel()
	select {
	case err := <-done:
		if err != nil {
			t.Errorf("runDaemon: %v", err)
		}
	case <-time.After(20 * time.Second):
		t.Fatal("daemon did not stop on context cancel")
	}
}
