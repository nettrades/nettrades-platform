package main

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// runningDaemon starts a daemon on dir, and gives a function that asks it and
// one that stops it.
func runningDaemon(t *testing.T, dir string, log *lateLog, with ...func(*options)) (ask func(method, path, body string, key ...string) (int, string), stop func()) {
	t.Helper()
	out := &lockedBuf{}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() {
		o := options{
			Addr: "127.0.0.1:0", DataDir: dir, TokenFile: filepath.Join(dir, "tok"), ServerBin: os.Args[0],
			Providers: []gpu.Provider{fakeGPU{}}, Logf: log.logf, Stdout: out,
			ExtraEnv: []string{"NT_FAKE_LLAMA=1"},
		}
		for _, change := range with {
			change(&o)
		}
		done <- runDaemon(ctx, o)
	}()
	stopped := false
	stop = func() {
		if stopped {
			return
		}
		stopped = true
		cancel()
		if err := <-done; err != nil {
			t.Error(err)
		}
	}
	t.Cleanup(stop)
	var line struct{ Addr string }
	for deadline := time.Now().Add(10 * time.Second); json.Unmarshal([]byte(out.String()), &line) != nil; time.Sleep(5 * time.Millisecond) {
		if time.Now().After(deadline) {
			t.Fatal("the daemon never announced its address")
		}
	}
	token, err := os.ReadFile(filepath.Join(dir, "tok"))
	if err != nil {
		t.Fatal(err)
	}
	// With a key it asks as another program does.
	return func(method, path, body string, key ...string) (int, string) {
		t.Helper()
		req, err := http.NewRequest(method, "http://"+line.Addr+path, strings.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Authorization", "Bearer "+strings.TrimSpace(append(key, string(token))[0]))
		res, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer res.Body.Close()
		b, _ := io.ReadAll(res.Body)
		return res.StatusCode, string(b)
	}, stop
}

func TestWhatIsSavedIsThereAfterARestart(t *testing.T) {
	dir := t.TempDir()
	const chat = "/v1/conversations/00000000-0000-4000-8000-000000000001"
	ask, stop := runningDaemon(t, dir, &lateLog{})
	if code, out := ask("PUT", chat, `{"title": "Mars", "from": 0, "messages": [{"role": "user", "content": "How long is a day?"}]}`); code != 200 {
		t.Fatal(code, out)
	}
	if code, out := ask("POST", "/v1/keys", `{"name": "editor", "scopes": ["models:read"]}`); code != 201 {
		t.Fatal(code, out)
	}

	// A second daemon on the same data runs without them, and says so.
	log := &lateLog{}
	log.markReturned() // so that it keeps every line
	second, stopSecond := runningDaemon(t, dir, log)
	if code, _ := second("GET", "/v1/conversations", ""); code != 503 {
		t.Errorf("a second daemon answers %d, want 503", code)
	}
	if code, _ := second("GET", "/v1/keys", ""); code != 501 {
		t.Errorf("keys of a second daemon: %d, want 501", code)
	}
	if code, _ := second("GET", "/v1/models", ""); code != 200 {
		t.Errorf("models of a second daemon: %d, want 200", code)
	}
	if said := strings.Join(log.lines(), "\n"); !strings.Contains(said, "another NETTRADES NODE program uses this database") {
		t.Errorf("its log: %s", said)
	}
	stopSecond()

	stop()
	ask, _ = runningDaemon(t, dir, &lateLog{})
	if code, out := ask("GET", chat, ""); code != 200 || !strings.Contains(out, "How long is a day?") {
		t.Errorf("after a restart: %d %s", code, out)
	}
	if code, out := ask("GET", "/v1/keys", ""); code != 200 || !strings.Contains(out, "editor") {
		t.Errorf("the keys after a restart: %d %s", code, out)
	}
	if code, _ := ask("DELETE", chat, ""); code != 204 {
		t.Errorf("DELETE = %d", code)
	}
}
