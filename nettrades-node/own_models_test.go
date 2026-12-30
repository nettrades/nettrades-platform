package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/supervisor"
)

func sumOf(text string) string {
	s := sha256.Sum256([]byte(text))
	return hex.EncodeToString(s[:])
}

func putModels(t *testing.T, dir string, files map[string]string) {
	t.Helper()
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	for name, text := range files {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
}

// #616: on a NODE of an organisation only its models run, under whatever name,
// with and without a connection to the Coordinator.
func TestOnlyTheOrganisationsModelsRun(t *testing.T) {
	dir := t.TempDir()
	putModels(t, filepath.Join(dir, "models"), map[string]string{"good.gguf": "good", "other.gguf": "other"})
	coordinator := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/nodes/enrol" {
			w.WriteHeader(201)
			_, _ = io.WriteString(w, `{"node_key":"nd-00000000000000aa","endpoint":"127.0.0.1","audience":"nettrades-coordinator","heartbeat_token_seconds":60}`)
			return
		}
		_, _ = io.WriteString(w, `{"status":"ok","policy":{"operational_mode":"sovereign","model_source":"catalogue","own_models":{"choice":"fixed","models":[{"name":"The Good One","sha256":"`+sumOf("good")+`"}]}}}`)
	}))
	defer coordinator.Close()
	chat := func(ask func(method, path, body string, key ...string) (int, string), model string) (int, string) {
		return ask("POST", "/v1/chat/completions", `{"model":"`+model+`","messages":[{"role":"user","content":"hi"}]}`)
	}

	ask, stop := runningDaemon(t, dir, &lateLog{})
	if code, out := chat(ask, "other.gguf"); code != 200 {
		t.Fatalf("a NODE alone: %d %s", code, out)
	}
	stop()

	if _, err := enrol(context.Background(), enrolOptions{Coordinator: coordinator.URL, TokenFile: "-", DataDir: dir, Hostname: "h"}, strings.NewReader("tok")); err != nil {
		t.Fatal(err)
	}
	for _, connected := range []bool{true, false} {
		if !connected {
			coordinator.Close()
		}
		ask, stop = runningDaemon(t, dir, &lateLog{})
		for deadline := time.Now().Add(10 * time.Second); ; time.Sleep(10 * time.Millisecond) {
			if _, out := ask("GET", "/v1/policy", ""); strings.Contains(out, "The Good One") {
				break
			}
			if time.Now().After(deadline) {
				t.Fatal("the rule never came")
			}
		}
		if code, out := chat(ask, "good.gguf"); code != 200 {
			t.Errorf("connected %v: the organisation's model: %d %s", connected, code, out)
		}
		code, out := chat(ask, "other.gguf")
		if code != 403 || !strings.Contains(out, `"model_not_allowed"`) || !strings.Contains(out, "The Good One") {
			t.Errorf("connected %v: another model: %d %s", connected, code, out)
		}
		// Not under another name either, nor by a download.
		putModels(t, filepath.Join(dir, "models"), map[string]string{"The-Good-One.gguf": "other"})
		if code, out := chat(ask, "The-Good-One.gguf"); code != 403 {
			t.Errorf("connected %v: another model with this name: %d %s", connected, code, out)
		}
		body := `{"url":"https://huggingface.co/o/r/resolve/c/x.gguf","filename":"x.gguf","sha256":"` + sumOf("other") + `"}`
		if code, out := ask("POST", "/v1/models/download", body); code != 403 || !strings.Contains(out, `"model_not_allowed"`) {
			t.Errorf("connected %v: a download: %d %s", connected, code, out)
		}
		// The list says which ones may run.
		_, out = ask("GET", "/v1/models", "")
		if strings.Count(out, `"allowed":true`) != 1 || !strings.Contains(out, `"allowed":false`) {
			t.Errorf("connected %v: the list: %s", connected, out)
		}
		stop()
	}
}

// A rule that comes later stops a model that runs already.
func TestAModelThatIsNoLongerAllowedStops(t *testing.T) {
	dir := t.TempDir()
	putModels(t, dir, map[string]string{"a.gguf": "a"})
	rule := policy.AnyModel()
	own := &ownModels{rule: func() policy.OwnModels { return rule }}
	eng := engine.New(engine.Config{
		ServerBin: os.Args[0], ModelsDir: dir, ReadyWithin: 10 * time.Second, Logf: t.Logf,
		Super: supervisor.Config{Env: append(os.Environ(), "NT_FAKE_LLAMA=1")}, Allowed: own.allowed,
	})
	defer eng.Close(context.Background())
	if _, err := eng.Ensure(t.Context(), "a.gguf"); err != nil {
		t.Fatal(err)
	}
	own.stopWhatIsNotAllowed(t.Context(), eng, t.Logf)
	if eng.Current() != "a.gguf" {
		t.Fatal("any model may run, and it was stopped")
	}
	rule = policy.OwnModels{Choice: policy.OwnModelsListed}
	own.stopWhatIsNotAllowed(t.Context(), eng, t.Logf)
	if eng.Current() != "" || eng.Status().State == supervisor.StateRunning {
		t.Error("it still runs")
	}
}

// A file is read once, and again when it is another one.
func TestAFileIsReadAgainWhenItChanges(t *testing.T) {
	dir := t.TempDir()
	putModels(t, dir, map[string]string{"a.gguf": "first"})
	own := &ownModels{rule: func() policy.OwnModels {
		return policy.OwnModels{Choice: policy.OwnModelsListed, Models: []policy.OwnModel{{Name: "First", SHA256: sumOf("first")}}}
	}}
	path := filepath.Join(dir, "a.gguf")
	if _, known := own.isAllowed(path); known {
		t.Error("it wasn't read yet")
	}
	if err := own.allowed(t.Context(), path); err != nil {
		t.Fatal(err)
	}
	if allowed, known := own.isAllowed(path); !allowed || !known {
		t.Error("it was read, and is allowed")
	}
	putModels(t, dir, map[string]string{"a.gguf": "another"})
	if err := own.allowed(t.Context(), path); err == nil {
		t.Error("the file is another one now")
	}
	ended, end := context.WithCancel(t.Context())
	end()
	putModels(t, dir, map[string]string{"b.gguf": "first"})
	if err := own.allowed(ended, filepath.Join(dir, "b.gguf")); err == nil {
		t.Error("nobody waits any more, and it was allowed all the same")
	}
}
