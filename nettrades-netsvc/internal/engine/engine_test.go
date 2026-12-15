package engine_test

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/api"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/supervisor"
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
	var args []string
	for i, a := range os.Args {
		if a == "--" {
			args = os.Args[i+1:]
		}
	}
	fs.Parse(args)
	mux := http.NewServeMux()
	mux.HandleFunc("/health", func(w http.ResponseWriter, _ *http.Request) { io.WriteString(w, `{"status":"ok"}`) })
	mux.HandleFunc("/v1/chat/completions", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{"model_file": filepath.Base(*model), "auth": r.Header.Get("Authorization")})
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

func newManager(t *testing.T) (*engine.Manager, string) {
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
			Env:         append(os.Environ(), "NT_FAKE_LLAMA=1"),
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

func TestModelPathRejectsEscapes(t *testing.T) {
	m, _ := newManager(t)
	for _, bad := range []string{"../a.gguf", "a/b.gguf", `..\a.gguf`, "a.bin", "", "/etc/passwd", ".gguf", "a.gguf\x00"} {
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
	if b := ask("a.gguf"); !strings.Contains(b, `"model_file":"a.gguf"`) || !strings.Contains(b, `"auth":""`) {
		t.Errorf("a: %s", b)
	}
	if b := ask("b.gguf"); !strings.Contains(b, `"model_file":"b.gguf"`) {
		t.Errorf("b: %s", b)
	}
}
