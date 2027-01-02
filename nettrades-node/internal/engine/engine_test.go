package engine_test

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/api"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/proctest"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/supervisor"
)

// TestHelperLlama is a stand-in llama-server. It takes the same --model /
// --host / --port / --alias flags, answers /health and streams a chat reply
// that names the model file it was started with.
func TestHelperLlama(t *testing.T) {
	if os.Getenv("NT_FAKE_LLAMA") == "" {
		return
	}
	fs := flag.NewFlagSet("llama", flag.ExitOnError)
	model := fs.String("model", "", "")
	host := fs.String("host", "", "")
	port := fs.String("port", "", "")
	fs.String("alias", "", "")
	eyes := fs.String("mmproj", "", "")
	fs.String("ngl", "", "")
	keyFile := fs.String("api-key-file", "", "")
	fs.Bool("no-ui", false, "")
	budget := fs.String("reasoning-budget", "", "")
	fs.String("reasoning-budget-message", "", "")
	thinking := fs.String("reasoning", "", "")
	var args []string
	for i, a := range os.Args {
		if a == "--" {
			args = os.Args[i+1:]
		}
	}
	if os.Getenv("NT_FAKE_BROKEN") != "" {
		// What the real loader printed for the Ubuntu 24.04 arm64 build on Ubuntu 22.04.
		fmt.Fprintln(os.Stderr, "llama-server: /lib/aarch64-linux-gnu/libc.so.6: version `GLIBC_2.38' not found (required by libllama-server-impl.so)")
		os.Exit(127)
	}
	if len(args) == 1 && args[0] == "--version" {
		fmt.Fprintln(os.Stderr, "version: 1.1.1-fake (build 1)")
		os.Exit(0)
	}
	if len(args) == 1 && args[0] == "--list-devices" {
		fmt.Println(os.Getenv("NT_FAKE_DEVICES"))
		os.Exit(0)
	}
	fs.Parse(args)
	mux := http.NewServeMux()
	started := time.Now()
	slow, _ := time.ParseDuration(os.Getenv("NT_FAKE_LOAD"))
	if os.Getenv("NT_FAKE_CRASH") != "" {
		os.Exit(7) // a model that crashes llama-server on load
	}
	mux.HandleFunc("/health", func(w http.ResponseWriter, _ *http.Request) {
		if time.Since(started) < slow { // "loading model"
			w.WriteHeader(503)
			return
		}
		io.WriteString(w, `{"status":"ok"}`)
	})
	mux.HandleFunc("/v1/chat/completions", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		if lost := os.Getenv("NT_FAKE_LOST_GPU"); lost != "" {
			if _, err := os.Stat(lost); err == nil {
				w.WriteHeader(500)
				return
			}
		}
		cwd, _ := os.Getwd()
		json.NewEncoder(w).Encode(map[string]any{"model_file": filepath.Base(*model), "auth": r.Header.Get("Authorization"), "cwd": cwd,
			"thinking": *thinking, "budget": *budget, "eyes": filepath.Base(*eyes)})
	})
	// Like llama-server: with --api-key-file every route but /health needs the key.
	var handler http.Handler = mux
	if *keyFile != "" {
		kb, _ := os.ReadFile(*keyFile)
		key := strings.TrimSpace(string(kb))
		handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/health" && r.Header.Get("Authorization") != "Bearer "+key {
				w.WriteHeader(401)
				return
			}
			mux.ServeHTTP(w, r)
		})
	}
	srv := &http.Server{Addr: *host + ":" + *port, Handler: handler}
	go func() {
		c := make(chan os.Signal, 1)
		signal.Notify(c, syscall.SIGTERM, os.Interrupt)
		<-c
		srv.Close()
	}()
	srv.ListenAndServe()
	os.Exit(0)
}

func newManager(t *testing.T) (*engine.Manager, string) { return newManagerEnv(t) }

func newManagerEnv(t *testing.T, env ...string) (*engine.Manager, string) {
	dir := t.TempDir()
	for _, n := range []string{"a.gguf", "b.gguf"} {
		os.WriteFile(filepath.Join(dir, n), []byte("x"), 0o644)
	}
	os.WriteFile(filepath.Join(dir, "notes.txt"), []byte("x"), 0o644)
	m := engine.New(engine.Config{
		ServerBin: os.Args[0],
		ModelsDir: dir,
		// Everything after "--" reaches the fake's flag parser.
		ExtraArgs:   nil,
		ReadyWithin: 15 * time.Second,
		Logf:        t.Logf,
		Super: supervisor.Config{
			Env:         append(append(os.Environ(), "NT_FAKE_LLAMA=1"), env...),
			StopTimeout: time.Second,
		},
	})
	return m, dir
}

// The fake is launched as `<testbinary> --model ...`; the testing package
// would reject those flags, so route through a tiny shim: TestMain rewrites.
func TestMain(m *testing.M) {
	if os.Getenv("NT_FAKE_LLAMA") != "" {
		// Re-enter as the helper test with our flags after "--".
		os.Args = append([]string{os.Args[0], "-test.run=TestHelperLlama", "--"}, os.Args[1:]...)
		// flag parsing of the testing package stops at "--".
	}
	os.Exit(m.Run())
}

func TestModelsListsOnlyGGUF(t *testing.T) {
	m, _ := newManager(t)
	ms, err := m.Models()
	if err != nil || len(ms) != 2 || ms[0].Name != "a.gguf" || ms[1].Name != "b.gguf" {
		t.Fatalf("%v %v", ms, err)
	}
}

// tinyGGUF is a GGUF header with an architecture, a context length and a
// chat template, and no tensors.
func tinyGGUF(arch string, ctx uint32, template string) []byte {
	var b []byte
	u32 := func(v uint32) { b = binary.LittleEndian.AppendUint32(b, v) }
	u64 := func(v uint64) { b = binary.LittleEndian.AppendUint64(b, v) }
	str := func(s string) { u64(uint64(len(s))); b = append(b, s...) }
	b = append(b, "GGUF"...)
	u32(3)
	u64(0)
	u64(3)
	str("general.architecture")
	u32(8)
	str(arch)
	str(arch + ".context_length")
	u32(4)
	u32(ctx)
	str("tokenizer.chat_template")
	u32(8)
	str(template)
	return b
}

// #184: GET /v1/models shows each model's context length and whether it
// can call tools, read from the file's metadata.
func TestModelsReportCapabilities(t *testing.T) {
	m, dir := newManager(t)
	os.WriteFile(filepath.Join(dir, "tools.gguf"), tinyGGUF("qwen3", 40960, "{% if tools %}x{% endif %}"), 0o644)
	os.WriteFile(filepath.Join(dir, "plain.gguf"), tinyGGUF("llama", 8192, "{{ messages }}"), 0o644)
	ms, err := m.Models()
	if err != nil {
		t.Fatal(err)
	}
	got := map[string]engine.Model{}
	for _, x := range ms {
		got[x.Name] = x
	}
	if x := got["tools.gguf"]; x.ContextLength != 40960 || !x.ToolCalls || x.Vision {
		t.Errorf("tools.gguf: %+v", x)
	}
	if x := got["plain.gguf"]; x.ContextLength != 8192 || x.ToolCalls {
		t.Errorf("plain.gguf: %+v", x)
	}
	// A file that isn't readable GGUF is still listed, without capabilities.
	if x, ok := got["a.gguf"]; !ok || x.ContextLength != 0 || x.ToolCalls {
		t.Errorf("a.gguf: %+v %v", x, ok)
	}
	// Replaced by another model under the same name: read again.
	os.WriteFile(filepath.Join(dir, "plain.gguf"), tinyGGUF("llama", 4096, "{% for tool in tools %}{% endfor %}x"), 0o644)
	ms, _ = m.Models()
	for _, x := range ms {
		if x.Name == "plain.gguf" && (x.ContextLength != 4096 || !x.ToolCalls) {
			t.Errorf("after replacing plain.gguf: %+v", x)
		}
	}
}

// A model thinks as its maker chose, and never without end. What the
// organisation or the person set for the engine comes last, so it counts.
func TestThinkingFollowsTheMakerAndHasALimit(t *testing.T) {
	m, dir := newManager(t)
	ctx := context.Background()
	defer m.Close(ctx)
	os.WriteFile(filepath.Join(dir, "tiny.gguf"), tinyGGUF("qwen35", 4096, "{% if enable_thinking is defined and enable_thinking is true %}<think>{% endif %}"), 0o644)
	os.WriteFile(filepath.Join(dir, "large.gguf"), tinyGGUF("qwen35", 4096, "{% if enable_thinking is defined and enable_thinking is false %}</think>{% endif %}"), 0o644)
	for model, want := range map[string]string{"tiny.gguf": "off", "large.gguf": "", "a.gguf": ""} {
		url, err := m.Ensure(ctx, model)
		if err != nil {
			t.Fatal(err)
		}
		req, _ := http.NewRequest("POST", url+"/v1/chat/completions", strings.NewReader("{}"))
		req.Header.Set("Authorization", "Bearer "+m.UpstreamKey())
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		var got struct{ Thinking, Budget string }
		err = json.NewDecoder(resp.Body).Decode(&got)
		resp.Body.Close()
		if err != nil || got.Thinking != want || got.Budget != "4096" {
			t.Errorf("%s: %+v %v, want thinking %q", model, got, err, want)
		}
	}
	ms, _ := m.Models()
	for _, x := range ms {
		if want := map[string]string{"tiny.gguf": "off", "large.gguf": "on"}[x.Name]; x.Thinking != want {
			t.Errorf("%s: thinking %q, want %q", x.Name, x.Thinking, want)
		}
	}
}

func TestModelPathRejectsEscapes(t *testing.T) {
	m, _ := newManager(t)
	for _, bad := range []string{"../a.gguf", "a/b.gguf", `..\a.gguf`, "a.bin", "", "/etc/passwd", ".gguf", "a.gguf\x00", "NUL.gguf", "com1.gguf", "lpt9.GGUF"} {
		if _, err := m.ModelPath(bad); err != engine.ErrBadModelName {
			t.Errorf("%q: want ErrBadModelName, got %v", bad, err)
		}
	}
	if _, err := m.ModelPath("zzz.gguf"); err != engine.ErrNoSuchModel {
		t.Errorf("missing file: %v", err)
	}
}

func TestEnsureLoadsReusesSwapsAndCloses(t *testing.T) {
	m, _ := newManager(t)
	ctx := context.Background()
	defer m.Close(ctx)

	u1, err := m.Ensure(ctx, "a.gguf")
	if err != nil {
		t.Fatal(err)
	}
	pid1 := m.Status().PID
	if got := m.Current(); got != "a.gguf" {
		t.Errorf("current = %q", got)
	}
	u1b, err := m.Ensure(ctx, "a.gguf")
	if err != nil || u1b != u1 || m.Status().PID != pid1 {
		t.Errorf("same model must reuse the running server: %v %s %s", err, u1, u1b)
	}
	u2, err := m.Ensure(ctx, "b.gguf")
	if err != nil {
		t.Fatal(err)
	}
	if u2 == u1 || m.Status().PID == pid1 || m.Current() != "b.gguf" {
		t.Errorf("different model must swap the process")
	}
	if _, err := m.Ensure(ctx, "nope.gguf"); err != engine.ErrNoSuchModel {
		t.Errorf("missing model must error, never substitute: %v", err)
	}
	if m.Current() != "b.gguf" {
		t.Errorf("a failed Ensure must not change the loaded model")
	}
	if err := m.Close(ctx); err != nil {
		t.Fatal(err)
	}
	if st := m.Status(); st.State != supervisor.StateStopped {
		t.Errorf("after Close: %+v", st)
	}
}

// End to end: HTTP API -> engine -> supervisor -> (fake) llama-server.
func TestEndToEndChatThroughAPI(t *testing.T) {
	m, dir := newManager(t)
	defer m.Close(context.Background())
	h := api.New(api.Deps{
		Token: "t", Engine: m, Downloads: models.NewDownloader(dir),
		GPUs: func(context.Context) gpu.Result { return gpu.Result{} },
	})
	ts := httptest.NewServer(h)
	defer ts.Close()

	ask := func(model string) string {
		req, _ := http.NewRequest("POST", ts.URL+"/v1/chat/completions",
			strings.NewReader(fmt.Sprintf(`{"model":%q,"messages":[]}`, model)))
		req.Header.Set("Authorization", "Bearer t")
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		b, _ := io.ReadAll(resp.Body)
		if resp.StatusCode != 200 {
			t.Fatalf("%s -> %d %s", model, resp.StatusCode, b)
		}
		return string(b)
	}
	if b := ask("a.gguf"); !strings.Contains(b, `"model_file":"a.gguf"`) {
		t.Errorf("a: %s", b)
	}
	// The proxy sends llama-server its own key, never the daemon token.
	if k := m.UpstreamKey(); len(k) != 64 || !strings.Contains(ask("a.gguf"), `"auth":"Bearer `+k+`"`) {
		t.Errorf("upstream must receive the engine key %q", k)
	}
	// llama-server must run in its own directory (backend plugin search path).
	// The folders are compared and not their names: on macOS the system gives
	// /private/var for /var.
	var at struct{ Cwd string }
	b := ask("a.gguf")
	err := json.Unmarshal([]byte(b), &at)
	is, err1 := os.Stat(at.Cwd)
	want, err2 := os.Stat(filepath.Dir(os.Args[0]))
	if errors.Join(err, err1, err2) != nil || !os.SameFile(is, want) {
		t.Errorf("llama-server working directory must be its bundle dir %s: %s", filepath.Dir(os.Args[0]), b)
	}
	if b := ask("b.gguf"); !strings.Contains(b, `"model_file":"b.gguf"`) {
		t.Errorf("b: %s", b)
	}
}

func TestModelNameCaseInsensitiveExtension(t *testing.T) {
	m, dir := newManager(t)
	os.WriteFile(filepath.Join(dir, "Big.GGUF"), []byte("x"), 0o644)
	ms, _ := m.Models()
	found := false
	for _, x := range ms {
		found = found || x.Name == "Big.GGUF"
	}
	if !found {
		t.Errorf("Models() must list Big.GGUF: %v", ms)
	}
	if _, err := m.ModelPath("Big.GGUF"); err != nil {
		t.Errorf("a listed model must be usable: %v", err)
	}
	if !engine.ValidModelName("x.Gguf") || engine.ValidModelName("con.gguf") {
		t.Error("ValidModelName case rules wrong")
	}
}

// A model's file for pictures (#933): it belongs to its model, is none itself,
// and is used from the next request on, also when it comes later.
func TestAModelLooksAtPicturesWithItsOtherFile(t *testing.T) {
	m, dir := newManager(t)
	defer m.Close(context.Background())
	part := filepath.Join(dir, engine.PicturePart("a.gguf"))
	started := func(model string) string {
		t.Helper()
		base, err := m.Ensure(t.Context(), model)
		if err != nil {
			t.Fatal(err)
		}
		req, _ := http.NewRequest("POST", base+"/v1/chat/completions", nil)
		req.Header.Set("Authorization", "Bearer "+m.UpstreamKey())
		r, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer r.Body.Close()
		var said struct{ Eyes string }
		if err := json.NewDecoder(r.Body).Decode(&said); err != nil {
			t.Fatal(err)
		}
		return said.Eyes
	}
	sees := func() string {
		t.Helper()
		all, err := m.Models()
		if err != nil {
			t.Fatal(err)
		}
		var out []string
		for _, x := range all {
			out = append(out, fmt.Sprintf("%s:%v", x.Name, x.Vision))
		}
		return strings.Join(out, " ")
	}
	if eyes := started("a.gguf"); eyes != "." || sees() != "a.gguf:false b.gguf:false" {
		t.Errorf("without the file: %q, %s", eyes, sees())
	}
	pid := m.Status().PID
	if err := os.WriteFile(part, []byte("projector"), 0o644); err != nil {
		t.Fatal(err)
	}
	if eyes := started("a.gguf"); eyes != "mmproj-a.gguf" || sees() != "a.gguf:true b.gguf:false" {
		t.Errorf("with it: %q, %s", eyes, sees())
	}
	again := m.Status().PID
	if started("a.gguf"); pid == again || m.Status().PID != again {
		t.Error("it starts again once, when the file has come")
	}
	if eyes := started("b.gguf"); eyes != "." {
		t.Errorf("another model got it: %q", eyes)
	}
	for _, name := range []string{"mmproj-a.gguf", "MMPROJ-a.gguf"} {
		if _, err := m.Ensure(t.Context(), name); !errors.Is(err, engine.ErrNoSuchModel) {
			t.Errorf("%s was started as a model: %v", name, err)
		}
	}
	if freed, err := m.Delete(t.Context(), "a.gguf"); err != nil || freed != int64(len("x")+len("projector")) {
		t.Errorf("deleted: %d %v", freed, err)
	}
	if _, err := os.Stat(part); !errors.Is(err, os.ErrNotExist) {
		t.Error("the file stays without its model")
	}
}

func TestModelPathRefusesSymlink(t *testing.T) {
	m, dir := newManager(t)
	if err := os.Symlink("/etc/hostname", filepath.Join(dir, "link.gguf")); err != nil {
		t.Skip("symlinks unavailable on this host")
	}
	if _, err := m.ModelPath("link.gguf"); err != engine.ErrNoSuchModel {
		t.Errorf("a symlinked model must not be loaded: %v", err)
	}
}

func TestStatusNotBlockedDuringSlowLoad(t *testing.T) {
	m, _ := newManagerEnv(t, "NT_FAKE_LOAD=1500ms")
	defer m.Close(context.Background())
	done := make(chan error, 1)
	go func() { _, err := m.Ensure(context.Background(), "a.gguf"); done <- err }()
	time.Sleep(300 * time.Millisecond) // the load is in progress now
	start := time.Now()
	for i := 0; i < 5; i++ {
		_ = m.Status()
		_ = m.Current()
	}
	if d := time.Since(start); d > 100*time.Millisecond {
		t.Errorf("Status/Current blocked for %s during a model load (/health would hang)", d)
	}
	if err := <-done; err != nil {
		t.Fatal(err)
	}
}

func TestCloseAbortsLoadAndLeavesNoChild(t *testing.T) {
	m, _ := newManagerEnv(t, "NT_FAKE_LOAD=1h") // never becomes ready
	done := make(chan error, 1)
	go func() { _, err := m.Ensure(context.Background(), "a.gguf"); done <- err }()
	deadline := time.Now().Add(5 * time.Second)
	for m.Status().PID == 0 && time.Now().Before(deadline) {
		time.Sleep(10 * time.Millisecond)
	}
	pid := m.Status().PID
	if pid == 0 {
		t.Fatal("child never started")
	}
	start := time.Now()
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := m.Close(ctx); err != nil {
		t.Fatal(err)
	}
	if err := <-done; err != engine.ErrClosed {
		t.Errorf("Ensure must return ErrClosed, got %v", err)
	}
	if d := time.Since(start); d > 5*time.Second {
		t.Errorf("Close took %s; it must not wait for ReadyWithin", d)
	}
	if proctest.Alive(pid) {
		t.Errorf("llama-server %d still running after Close", pid)
	}
	if _, err := m.Ensure(context.Background(), "a.gguf"); err != engine.ErrClosed {
		t.Errorf("Ensure after Close must be ErrClosed: %v", err)
	}
}

func TestConcurrentEnsureIsSerialised(t *testing.T) {
	m, _ := newManager(t)
	defer m.Close(context.Background())
	var wg sync.WaitGroup
	errs := make(chan error, 8)
	for i := 0; i < 8; i++ {
		model := []string{"a.gguf", "b.gguf"}[i%2]
		wg.Add(1)
		go func() {
			defer wg.Done()
			_, err := m.Ensure(context.Background(), model)
			errs <- err
		}()
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		if err != nil {
			t.Errorf("concurrent Ensure: %v", err)
		}
	}
	st := m.Status()
	if st.State != supervisor.StateRunning || st.PID == 0 {
		t.Fatalf("one llama-server must be running: %+v", st)
	}
	cur := m.Current()
	if cur != "a.gguf" && cur != "b.gguf" {
		t.Errorf("current = %q", cur)
	}
	// Exactly one fake llama-server process may exist (this binary in helper
	// mode). Counting needs /proc; elsewhere the supervisor state above is
	// the check.
	if n, ok := countHelpers(); ok && n != 1 {
		t.Errorf("want exactly 1 llama-server process, found %d", n)
	}
}

// countHelpers counts live child processes of this test running as the fake.
// ok is false where /proc does not exist.
func countHelpers() (n int, ok bool) {
	ents, err := os.ReadDir("/proc")
	if err != nil {
		return 0, false
	}
	me := strconv.Itoa(os.Getpid())
	for _, e := range ents {
		stat, err := os.ReadFile(filepath.Join("/proc", e.Name(), "stat"))
		if err != nil {
			continue
		}
		f := strings.Fields(string(stat[strings.LastIndexByte(string(stat), ')')+1:]))
		if len(f) < 2 || f[1] != me || f[0] == "Z" {
			continue
		}
		env, _ := os.ReadFile(filepath.Join("/proc", e.Name(), "environ"))
		if strings.Contains(string(env), "NT_FAKE_LLAMA=1") {
			n++
		}
	}
	return n, true
}

func TestCrashingModelFailsFastInsteadOfWaiting(t *testing.T) {
	m, _ := newManagerEnv(t, "NT_FAKE_CRASH=1")
	defer m.Close(context.Background())
	start := time.Now()
	_, err := m.Ensure(context.Background(), "a.gguf")
	if err == nil {
		t.Fatal("a crashing llama-server must be an error")
	}
	// MaxCrashes(5) with backoff 0.5+1+2+4s is about 8s; ReadyWithin is 15s.
	if d := time.Since(start); d > 12*time.Second {
		t.Errorf("Ensure waited %s; it should stop once the supervisor gives up", d)
	}
	if !strings.Contains(err.Error(), "failed") {
		t.Errorf("error should say the server failed: %v", err)
	}
}

func TestPreflightOK(t *testing.T) {
	m, _ := newManager(t)
	c := m.Preflight(context.Background())
	if !c.Done || !c.OK || c.Version != "1.1.1-fake (build 1)" {
		t.Fatalf("%+v", c)
	}
}

func TestTheCardsThatTheEngineCanUse(t *testing.T) {
	for said, want := range map[string]string{
		"Available devices:\n  Vulkan0: NVIDIA GeForce RTX 5070 Ti (16303 MiB, 15000 MiB free)\n  Vulkan1: Intel(R) UHD Graphics (TGL GT1) (7000 MiB, 1 MiB free)": "[NVIDIA GeForce RTX 5070 Ti Intel(R) UHD Graphics (TGL GT1)]",
		"ggml_vulkan: No devices found.\nAvailable devices:\n  (none)":                                                                                             "[]",
		"something else": "error",
	} {
		m, _ := newManagerEnv(t, "NT_FAKE_DEVICES="+said)
		cards, err := m.Cards(t.Context())
		got := fmt.Sprint(cards)
		if err != nil {
			got = "error"
		}
		if got != want {
			t.Errorf("%q: %s", said, got)
		}
		m.Close(t.Context())
	}
}

func TestBrokenEngineIsReportedNotCrashLooped(t *testing.T) {
	m, _ := newManagerEnv(t, "NT_FAKE_BROKEN=1")
	defer m.Close(context.Background())
	if c := m.Check(); c.Done {
		t.Fatal("Check must be not-done before Preflight runs")
	}
	c := m.Preflight(context.Background())
	if c.OK || !strings.Contains(c.Error, "GLIBC_2.38") || !strings.Contains(c.Error, "needs glibc 2.38") {
		t.Fatalf("preflight must explain the loader failure: %+v", c)
	}
	start := time.Now()
	_, err := m.Ensure(context.Background(), "a.gguf")
	if !errors.Is(err, engine.ErrEngineUnusable) || time.Since(start) > time.Second {
		t.Errorf("Ensure must fail at once with ErrEngineUnusable, got %v after %s", err, time.Since(start))
	}
	if m.Status().PID != 0 {
		t.Error("no llama-server must have been started")
	}
}

// Anything other than the daemon talking to llama-server's loopback port
// directly must be refused (the daemon token would otherwise be bypassable).
func TestEnginePortRequiresItsKey(t *testing.T) {
	m, _ := newManager(t)
	defer m.Close(context.Background())
	base, err := m.Ensure(context.Background(), "a.gguf")
	if err != nil {
		t.Fatal(err)
	}
	for _, auth := range []string{"", "Bearer nope", "Bearer " + strings.Repeat("0", 64)} {
		req, _ := http.NewRequest("POST", base+"/v1/chat/completions", strings.NewReader("{}"))
		if auth != "" {
			req.Header.Set("Authorization", auth)
		}
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		resp.Body.Close()
		if resp.StatusCode != 401 {
			t.Errorf("direct request with %q: want 401, got %d", auth, resp.StatusCode)
		}
	}
	if resp, err := http.Get(base + "/health"); err != nil || resp.StatusCode != 200 {
		t.Errorf("/health stays public: %v", err)
	}
	// The key never appears on llama-server's command line.
	if b, err := os.ReadFile(fmt.Sprintf("/proc/%d/cmdline", m.Status().PID)); err == nil {
		if strings.Contains(string(b), m.UpstreamKey()) {
			t.Error("engine key visible in the process command line")
		}
		if !strings.Contains(string(b), "--api-key-file") || !strings.Contains(string(b), "--no-ui") {
			t.Errorf("expected --api-key-file and --no-ui in %q", b)
		}
	}
	keyDir := filepath.Dir(strings.SplitN(argAfter(t, m.Status().PID, "--api-key-file"), "\x00", 2)[0])
	if keyDir != "." {
		if fi, err := os.Stat(keyDir); err != nil || fi.Mode().Perm() != 0o700 {
			t.Errorf("key dir %s must be 0700: %v", keyDir, err)
		}
	}
	m.Close(context.Background())
	if keyDir != "." {
		if _, err := os.Stat(keyDir); !os.IsNotExist(err) {
			t.Error("key directory must be removed on Close")
		}
	}
}

func argAfter(t *testing.T, pid int, flag string) string {
	b, err := os.ReadFile(fmt.Sprintf("/proc/%d/cmdline", pid))
	if err != nil {
		return ""
	}
	parts := strings.Split(string(b), "\x00")
	for i, p := range parts {
		if p == flag && i+1 < len(parts) {
			return parts[i+1]
		}
	}
	return ""
}

// Unload (Launcher retest A4): stop the loaded model and free its memory;
// the daemon keeps running and the next request loads a model again.
func TestUnloadStopsTheEngineAndTheNextChatReloads(t *testing.T) {
	m, _ := newManager(t)
	ctx := context.Background()
	defer m.Close(ctx)

	if name, err := m.Unload(ctx); err != nil || name != "" {
		t.Fatalf("unload with nothing loaded: %q %v", name, err)
	}
	if _, err := m.Ensure(ctx, "a.gguf"); err != nil {
		t.Fatal(err)
	}
	pid := m.Status().PID
	name, err := m.Unload(ctx)
	if err != nil || name != "a.gguf" {
		t.Fatalf("unload: %q %v", name, err)
	}
	if m.Current() != "" || m.Status().State != supervisor.StateStopped {
		t.Errorf("after unload: current %q, status %+v", m.Current(), m.Status())
	}
	if proctest.Alive(pid) {
		t.Errorf("llama-server (pid %d) still running after unload", pid)
	}
	if _, err := m.Ensure(ctx, "a.gguf"); err != nil || m.Current() != "a.gguf" {
		t.Fatalf("the next request must load the model again: %v", err)
	}
	if err := m.Close(ctx); err != nil {
		t.Fatal(err)
	}
	if _, err := m.Unload(ctx); err != engine.ErrClosed {
		t.Errorf("unload after Close: %v", err)
	}
}

// A model that nobody has asked for doesn't push another one out (#939).
func TestAModelThatNobodyAskedForTakesNoPlace(t *testing.T) {
	m, _ := newManager(t)
	ctx := context.Background()
	defer m.Close(ctx)
	if _, err := m.EnsureInstead(ctx, "a.gguf", ""); err != nil {
		t.Fatalf("nothing was loaded: %v", err)
	}
	if _, err := m.EnsureInstead(ctx, "b.gguf", ""); err != engine.ErrTaken || m.Current() != "a.gguf" {
		t.Fatalf("%v, %q runs", err, m.Current())
	}
	if _, err := m.EnsureInstead(ctx, "b.gguf", "a.gguf"); err != nil || m.Current() != "b.gguf" {
		t.Fatalf("%v, %q runs", err, m.Current())
	}
}

// Try is how the NODE learns that a model doesn't answer after the computer slept.
func TestTheModelIsAskedForAWord(t *testing.T) {
	lost := filepath.Join(t.TempDir(), "lost")
	m, _ := newManagerEnv(t, "NT_FAKE_LOST_GPU="+lost)
	defer m.Close(context.Background())
	if err := m.Try(t.Context()); err != nil {
		t.Errorf("without a model: %v", err)
	}
	if _, err := m.Ensure(t.Context(), "a.gguf"); err != nil {
		t.Fatal(err)
	}
	if err := m.Try(t.Context()); err != nil {
		t.Errorf("it answers: %v", err)
	}
	if err := os.WriteFile(lost, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	if err := m.Try(t.Context()); err == nil {
		t.Error("it doesn't answer, and nobody noticed")
	}
}
