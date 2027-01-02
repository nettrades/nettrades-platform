package main

import (
	"bufio"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/hostsafety"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/proctest"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/sandbox"
)

// The daemon test spawns this test binary as a fake llama-server, the same
// technique os/exec's own tests use. NT_FAKE_LLAMA switches TestMain into it.
func TestMain(m *testing.M) {
	if os.Getenv("NT_FAKE_RPC") == "1" && len(os.Args) == 3 && os.Args[2] == "list" {
		fmt.Fprintln(os.Stderr, "available devices:")
		fmt.Println("  CPU: A processor (64000 MiB, 64000 MiB free)")
		os.Exit(1)
	}
	// The daemon starts the fake engine through `sandbox-exec` (#190) on a
	// kernel with Landlock, with this test binary as "this program": so
	// every daemon test below also runs the engine confined.
	if len(os.Args) > 1 && os.Args[1] == sandbox.Command {
		fmt.Fprintln(os.Stderr, sandbox.Main(os.Args[2:]))
		os.Exit(70)
	}
	if os.Getenv("NT_FAKE_LLAMA") != "" {
		fs := flag.NewFlagSet("llama", flag.ExitOnError)
		model := fs.String("model", "", "")
		host := fs.String("host", "", "")
		port := fs.String("port", "", "")
		fs.String("alias", "", "")
		fs.String("ngl", "", "")
		// Host safety defaults (internal/hostsafety) passed by the daemon.
		for _, f := range []string{"fit", "fit-target", "ubatch-size", "prio", "poll", "threads"} {
			fs.String(f, "", "")
		}
		fs.String("api-key-file", "", "")
		fs.Bool("no-ui", false, "")
		fs.String("reasoning-budget", "", "")
		fs.String("reasoning-budget-message", "", "")
		fs.String("reasoning", "", "")
		if len(os.Args) == 2 && os.Args[1] == "--version" {
			// NT_FAKE_LLAMA_VERSION=slow-fail: a version check that takes a
			// while and then fails, so the daemon's engine check logs late
			// (TestDaemonBackgroundWorkEndsWithTheDaemon).
			if os.Getenv("NT_FAKE_LLAMA_VERSION") == "slow-fail" {
				time.Sleep(300 * time.Millisecond)
				fmt.Fprintln(os.Stderr, "fake engine: version check failed")
				os.Exit(1)
			}
			fmt.Fprintln(os.Stderr, "version: 1.1.1-fake (build 1)")
			os.Exit(0)
		}
		fs.Parse(os.Args[1:])
		mux := http.NewServeMux()
		mux.HandleFunc("/health", func(w http.ResponseWriter, _ *http.Request) { io.WriteString(w, `{"status":"ok"}`) })
		// How many answers the engine writes beside each other, and its context (#944).
		mux.HandleFunc("/props", func(w http.ResponseWriter, _ *http.Request) {
			io.WriteString(w, `{"total_slots":4,"default_generation_settings":{"n_ctx":32768}}`)
		})
		// A question with the word "together" is answered when a second one is
		// there as well, and fails when none comes.
		var waiting sync.Mutex
		var first chan struct{}
		together := func() bool {
			waiting.Lock()
			if first != nil {
				close(first)
				first = nil
				waiting.Unlock()
				return true
			}
			mine := make(chan struct{})
			first = mine
			waiting.Unlock()
			select {
			case <-mine:
				return true
			case <-time.After(15 * time.Second):
				return false
			}
		}
		mux.HandleFunc("/v1/chat/completions", func(w http.ResponseWriter, r *http.Request) {
			if strings.HasPrefix(filepath.Base(*model), "endless") {
				// A generation that never finishes: stream until the
				// connection or this process goes away.
				w.Header().Set("Content-Type", "text/event-stream")
				for {
					if _, err := io.WriteString(w, "data: {\"t\":\"x\"}\n\n"); err != nil {
						return
					}
					w.(http.Flusher).Flush()
					select {
					case <-r.Context().Done():
						return
					case <-time.After(50 * time.Millisecond):
					}
				}
			}
			if body, _ := io.ReadAll(r.Body); strings.Contains(string(body), "together") && !together() {
				http.Error(w, "nobody else came", http.StatusGatewayTimeout)
				return
			}
			json.NewEncoder(w).Encode(map[string]string{"model_file": filepath.Base(*model)})
		})
		// The Messages format (#184), served by the engine as well.
		mux.HandleFunc("/v1/messages", func(w http.ResponseWriter, r *http.Request) {
			json.NewEncoder(w).Encode(map[string]string{"type": "message", "model_file": filepath.Base(*model)})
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

// lateLog is a Logf that keeps the lines logged after the function under
// test has returned: only work that outlived it can log them.
type lateLog struct {
	mu       sync.Mutex
	returned bool
	late     []string
}

func (l *lateLog) logf(format string, args ...any) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.returned {
		l.late = append(l.late, fmt.Sprintf(format, args...))
	}
}

func (l *lateLog) markReturned() { l.mu.Lock(); defer l.mu.Unlock(); l.returned = true }

func (l *lateLog) lines() []string {
	l.mu.Lock()
	defer l.mu.Unlock()
	return append([]string(nil), l.late...)
}

// Work runDaemon starts in the background (the engine check, the
// Coordinator link) ends before runDaemon returns, so nothing is logged
// after the daemon has stopped (#228). The fake engine's version check
// takes 300 ms and then fails, which the engine check logs.
func TestDaemonBackgroundWorkEndsWithTheDaemon(t *testing.T) {
	slow := []string{"NT_FAKE_LLAMA=1", "NT_FAKE_LLAMA_VERSION=slow-fail"}

	t.Run("address refused", func(t *testing.T) {
		dir := t.TempDir()
		log := &lateLog{}
		err := runDaemon(context.Background(), options{
			Addr: "0.0.0.0:0", DataDir: dir, TokenFile: filepath.Join(dir, "tok"),
			ServerBin: os.Args[0], ExtraEnv: slow,
			Providers: []gpu.Provider{fakeGPU{}}, Logf: log.logf, Stdout: io.Discard,
		})
		log.markReturned()
		if err == nil || !strings.Contains(err.Error(), "loopback") {
			t.Fatalf("a non-loopback address must be refused, got %v", err)
		}
		time.Sleep(time.Second)
		if late := log.lines(); len(late) > 0 {
			t.Fatalf("logged after runDaemon returned: %q", late)
		}
	})

	t.Run("stopped during the engine check", func(t *testing.T) {
		dir := t.TempDir()
		log := &lateLog{}
		out := &lockedBuf{}
		ctx, cancel := context.WithCancel(context.Background())
		defer cancel()
		done := make(chan error, 1)
		go func() {
			done <- runDaemon(ctx, options{
				Addr: "127.0.0.1:0", DataDir: dir, TokenFile: filepath.Join(dir, "tok"),
				ServerBin: os.Args[0], ExtraEnv: slow,
				Providers: []gpu.Provider{fakeGPU{}}, Logf: log.logf, Stdout: out,
			})
		}()
		// Stop as soon as the daemon is listening, while the check runs.
		deadline := time.Now().Add(10 * time.Second)
		for !strings.Contains(out.String(), `"listening"`) {
			if time.Now().After(deadline) {
				t.Fatal("daemon never announced its address")
			}
			time.Sleep(5 * time.Millisecond)
		}
		cancel()
		select {
		case <-done:
		case <-time.After(30 * time.Second):
			t.Fatal("runDaemon did not return after its context was cancelled")
		}
		log.markReturned()
		time.Sleep(time.Second)
		if late := log.lines(); len(late) > 0 {
			t.Fatalf("logged after runDaemon returned: %q", late)
		}
	})
}

func TestParseRunArgsDefaults(t *testing.T) {
	o, err := parseRunArgs(nil)
	if err != nil {
		t.Fatal(err)
	}
	if o.Addr != "127.0.0.1:47800" || o.DataDir == "" || o.ServerBin == "" {
		t.Errorf("%+v", o)
	}
	if len(o.LlamaArgs) != 0 {
		t.Errorf("no --llama-arg must leave the choice to GPU detection, got %v", o.LlamaArgs)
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
	// A download that didn't finish before the daemon ended the last time.
	os.MkdirAll(filepath.Join(dir, "models"), 0o755)
	os.WriteFile(filepath.Join(dir, "models", "half.gguf.part"), []byte("12345"), 0o644)
	os.WriteFile(filepath.Join(dir, "models", "half.gguf.part.json"), []byte(`{"version":1,"sha256":"`+strings.Repeat("a", 64)+
		`","url":"https://huggingface.co/o/r/resolve/c/half.gguf","total_bytes":10,"safe_bytes":5}`), 0o600)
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
	// A NODE that isn't enrolled is in 100% Sovereign AI (#185).
	if _, b := get("/health", "GET", "", false); !strings.Contains(b, `"coordinator":{"enrolled":false,"error":"","operational_mode":"sovereign"}`) {
		t.Fatalf("health should show the mode of a NODE on its own: %s", b)
	}
	// The engine preflight runs in the background and lands in /health.
	checkDeadline := time.Now().Add(10 * time.Second)
	for {
		_, b := get("/health", "GET", "", false)
		if strings.Contains(b, `"engine_check":{"done":true,"ok":true,"version":"1.1.1-fake (build 1)"}`) {
			break
		}
		if time.Now().After(checkDeadline) {
			t.Fatalf("engine_check never reported ok: %s", b)
		}
		time.Sleep(20 * time.Millisecond)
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
	// The unfinished download is there to be continued or removed.
	var dls struct {
		Downloads []struct {
			ID, State, Filename string
			Downloaded          int64 `json:"downloaded_bytes"`
		}
		Free int64 `json:"free_bytes"`
	}
	if c, b := get("/v1/models/download", "GET", "", true); c != 200 || json.Unmarshal([]byte(b), &dls) != nil || dls.Free <= 0 ||
		len(dls.Downloads) != 1 || dls.Downloads[0].State != "paused" || dls.Downloads[0].Filename != "half.gguf" || dls.Downloads[0].Downloaded != 5 {
		t.Errorf("downloads after a restart: %d %s", c, b)
	} else if c, b := get("/v1/models/download/"+dls.Downloads[0].ID, "DELETE", "", true); c != 204 {
		t.Errorf("remove an unfinished download: %d %s", c, b)
	}
	if ents, _ := os.ReadDir(filepath.Join(dir, "models")); len(ents) != 0 {
		t.Errorf("a removed download leaves %v", ents)
	}
	os.WriteFile(filepath.Join(dir, "models", "tiny.gguf"), []byte("x"), 0o644)
	os.WriteFile(filepath.Join(dir, "models", "old.gguf"), []byte("xyz"), 0o644)
	if c, b := get("/v1/models/old.gguf", "DELETE", "", true); c != 200 || !strings.Contains(b, `"freed_bytes":3`) {
		t.Errorf("delete a model: %d %s", c, b)
	}
	if c, b := get("/v1/models", "GET", "", true); c != 200 || !strings.Contains(b, "tiny.gguf") || strings.Contains(b, "old.gguf") {
		t.Errorf("models: %d %s", c, b)
	}
	if c, b := get("/v1/chat/completions", "POST", `{"model":"tiny.gguf","messages":[]}`, true); c != 200 || !strings.Contains(b, `"model_file":"tiny.gguf"`) {
		t.Errorf("chat: %d %s", c, b)
	}
	if c, _ := get("/v1/chat/completions", "POST", `{"model":"missing.gguf"}`, true); c != 404 {
		t.Errorf("missing model: %d", c)
	}
	// #184: the policy. On its own the NODE serves Chat Completions only
	// until the person switches another format on; the setting is kept in
	// the data directory.
	if c, b := get("/v1/policy", "GET", "", true); c != 200 || !strings.Contains(b, `"api_formats":{"chat_completions":true,"responses":false,"messages":false}`) {
		t.Errorf("policy: %d %s", c, b)
	}
	if c, _ := get("/v1/messages", "POST", `{"model":"tiny.gguf","max_tokens":8,"messages":[]}`, true); c != 404 {
		t.Errorf("messages while switched off: %d", c)
	}
	if c, b := get("/v1/policy", "PUT", `{"operational_mode":"sovereign","api_formats":{"chat_completions":true,"responses":false,"messages":true}}`, true); c != 200 {
		t.Errorf("switch messages on: %d %s", c, b)
	}
	if _, err := os.Stat(filepath.Join(dir, "settings.json")); err != nil {
		t.Errorf("settings not kept: %v", err)
	}
	if c, b := get("/v1/messages", "POST", `{"model":"tiny.gguf","max_tokens":8,"messages":[]}`, true); c != 200 || !strings.Contains(b, `"type":"message"`) {
		t.Errorf("messages: %d %s", c, b)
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
		// The engine sandbox (#190): /health reports the level, and on a
		// kernel with Landlock the engine runs confined. no_new_privs is
		// set only by sandbox-exec, so it shows the engine went through it.
		var hs struct {
			Sandbox string `json:"engine_sandbox"`
		}
		json.Unmarshal([]byte(b), &hs)
		if want := string(sandbox.Detect(true)); hs.Sandbox != want {
			t.Errorf("engine_sandbox = %q, want %q", hs.Sandbox, want)
		}
		if runtime.GOOS == "linux" && sandbox.ABI() >= 1 && pid != 0 {
			st, _ := os.ReadFile(fmt.Sprintf("/proc/%d/status", pid))
			if !strings.Contains(string(st), "NoNewPrivs:\t1") {
				t.Errorf("the engine (pid %d) is not running under sandbox-exec", pid)
			}
			if sandbox.Detect(true) == sandbox.LevelFull && !strings.Contains(string(st), "Seccomp:\t2") {
				t.Errorf("the engine (pid %d) has no socket filter", pid)
			}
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
	if proctest.Alive(pid) {
		t.Errorf("llama-server pid %d still alive after daemon exit", pid)
	}
	if _, err := http.Get(base + "/health"); err == nil {
		t.Error("API still answering after shutdown")
	}
	// The engine key lived under <data dir>/run and is gone after shutdown.
	if ents, err := os.ReadDir(filepath.Join(dir, "run")); err != nil || len(ents) != 0 {
		t.Errorf("run dir must exist and be empty after shutdown: %v %v", ents, err)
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

func TestLlamaArgsFollowGPUs(t *testing.T) {
	cpu := gpu.Result{}
	igpu := gpu.Result{GPUs: []gpu.Info{{Vendor: "intel", Unified: true, VRAMTotalMiB: -1}}}
	dgpu := gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", VRAMTotalMiB: 16000}}}
	mac := gpu.Result{GPUs: []gpu.Info{{Vendor: "apple", Unified: true, VRAMTotalMiB: 32768}}}
	// Host safety defaults (issue #171): a GPU gets --fit with a reserve and
	// never -ngl 99 (an explicit -ngl stops llama.cpp's fit); the CPU only
	// gets -ngl 0. The CPU limits come after either.
	tail := " --prio -1 --poll 0 --threads 6"
	for _, c := range []struct {
		h    hostsafety.Host
		want string
	}{
		{hostsafety.Host{GPUs: cpu, Display: true, PhysicalCores: 8}, "-ngl 0" + tail},
		{hostsafety.Host{GPUs: igpu, Display: true, PhysicalCores: 8}, "-ngl 0" + tail},
		{hostsafety.Host{GPUs: dgpu, Display: true, PhysicalCores: 8}, "--fit on --fit-target 1536 --ubatch-size 128" + tail},
		{hostsafety.Host{GPUs: dgpu, Display: false, PhysicalCores: 8}, "--fit on --fit-target 512" + tail},
		{hostsafety.Host{GPUs: mac, Display: true, PhysicalCores: 8}, "--fit on --fit-target 1536 --ubatch-size 128" + tail},
	} {
		got, manual := llamaArgsFor(nil, c.h)
		if strings.Join(got, " ") != c.want || manual {
			t.Errorf("%+v display=%v: got %q (manual=%v) want %q", c.h.GPUs.GPUs, c.h.Display, strings.Join(got, " "), manual, c.want)
		}
	}
	got, manual := llamaArgsFor([]string{"-ngl", "20"}, hostsafety.Host{GPUs: dgpu, Display: true})
	if strings.Join(got, " ") != "-ngl 20" || !manual {
		t.Errorf("--llama-arg must win and be reported as manual, got %q manual=%v", strings.Join(got, " "), manual)
	}
}

// A2: a shutdown while a never-ending stream is being proxied must finish
// quickly and leave no llama-server behind.
func TestShutdownDuringStreamIsBounded(t *testing.T) {
	dir := t.TempDir()
	tokFile := filepath.Join(dir, "tok")
	out := &lockedBuf{}
	done := make(chan error, 1)
	go func() {
		done <- runDaemon(context.Background(), options{
			Addr: "127.0.0.1:0", DataDir: dir, TokenFile: tokFile, ServerBin: os.Args[0],
			ExtraEnv: []string{"NT_FAKE_LLAMA=1"}, Providers: []gpu.Provider{fakeGPU{}},
			Logf: t.Logf, Stdout: out,
		})
	}()
	addr := waitListening(t, out)
	os.WriteFile(filepath.Join(dir, "models", "endless.gguf"), []byte("x"), 0o644)
	tokB, _ := os.ReadFile(tokFile)
	tok := strings.TrimSpace(string(tokB))

	req, _ := http.NewRequest("POST", "http://"+addr+"/v1/chat/completions",
		strings.NewReader(`{"model":"endless.gguf","stream":true,"messages":[]}`))
	req.Header.Set("Authorization", "Bearer "+tok)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	buf := make([]byte, 64)
	if _, err := resp.Body.Read(buf); err != nil {
		t.Fatalf("stream did not start: %v", err)
	}
	var h struct {
		Engine struct{ PID int } `json:"engine"`
	}
	hr, _ := http.Get("http://" + addr + "/health")
	json.NewDecoder(hr.Body).Decode(&h)
	hr.Body.Close()

	sreq, _ := http.NewRequest("POST", "http://"+addr+"/v1/shutdown", nil)
	sreq.Header.Set("Authorization", "Bearer "+tok)
	start := time.Now()
	if r, err := http.DefaultClient.Do(sreq); err != nil || r.StatusCode != 202 {
		t.Fatalf("shutdown: %v", err)
	}
	select {
	case err := <-done:
		if err != nil {
			t.Errorf("runDaemon: %v", err)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("shutdown during a stream took more than 10s")
	}
	t.Logf("shutdown during stream took %s", time.Since(start))
	if time.Since(start) > 8*time.Second {
		t.Errorf("shutdown took %s", time.Since(start))
	}
	if h.Engine.PID == 0 || proctest.Alive(h.Engine.PID) {
		t.Errorf("llama-server pid %d still alive (or unknown)", h.Engine.PID)
	}
	io.Copy(io.Discard, resp.Body) // the stream must have ended, not hang
}

func waitListening(t *testing.T, out *lockedBuf) string {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		sc := bufio.NewScanner(strings.NewReader(out.String()))
		if sc.Scan() {
			var ev map[string]string
			if json.Unmarshal([]byte(sc.Text()), &ev) == nil && ev["event"] == "listening" {
				return ev["addr"]
			}
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatal("daemon never announced its address")
	return ""
}

// --engine-sandbox (#190): auto by default, off on request, nothing else.
func TestEngineSandboxFlag(t *testing.T) {
	o, _, err := parseRunFlags(nil)
	if err != nil || o.EngineSandbox != "auto" {
		t.Fatalf("default: %q, %v", o.EngineSandbox, err)
	}
	if o, _, err := parseRunFlags([]string{"--engine-sandbox", "off"}); err != nil || o.EngineSandbox != "off" {
		t.Fatalf("off: %q, %v", o.EngineSandbox, err)
	}
	if _, _, err := parseRunFlags([]string{"--engine-sandbox", "maybe"}); err == nil {
		t.Fatal("accepted --engine-sandbox maybe")
	}
	if _, err := installRunArgs("nettrades-node", []string{"--engine-sandbox", "off"}, func(string) bool { return true }); err != nil {
		t.Fatalf("install refused --engine-sandbox off: %v", err)
	}
}

// The engine and the programs with tools run in folders of their own, where a
// relative path would mean another place.
func TestTheDataFolderIsAbsolute(t *testing.T) {
	here := t.TempDir()
	t.Chdir(here)
	here, err := os.Getwd() // a temporary folder can be a link (macOS)
	if err != nil {
		t.Fatal(err)
	}
	for given, want := range map[string]string{
		"data":                       filepath.Join(here, "data"),
		"./data/../node":             filepath.Join(here, "node"),
		filepath.Join(here, "whole"): filepath.Join(here, "whole"),
	} {
		o, err := parseRunArgs([]string{"--data-dir", given})
		if err != nil || o.DataDir != want {
			t.Errorf("run --data-dir %s: %q (%v), want %q", given, o.DataDir, err, want)
		}
	}
	if o, err := parseRunArgs(nil); err != nil || !filepath.IsAbs(o.DataDir) {
		t.Errorf("without one: %q (%v)", o.DataDir, err)
	}
}
