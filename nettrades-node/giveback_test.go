package main

import (
	"context"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// gameGPU is a GPU whose free memory the test changes.
type gameGPU struct{ free *atomic.Int64 }

func (gameGPU) Name() string { return "fake" }
func (g gameGPU) Query(context.Context) ([]gpu.Info, error) {
	return []gpu.Info{{Vendor: "nvidia", Name: "Test GPU", VRAMTotalMiB: 8192, VRAMFreeMiB: g.free.Load()}}, nil
}

// #173: another program takes the memory of the GPU. The model is stopped, the
// daemon says why, and the next request loads it again, also without a name.
func TestTheModelGivesItsMemoryBack(t *testing.T) {
	dir := t.TempDir()
	putModels(t, dir+"/models", map[string]string{"m.gguf": "x"})
	var free atomic.Int64
	free.Store(8000)
	ask, _ := runningDaemon(t, dir, &lateLog{}, func(o *options) { o.Providers = []gpu.Provider{gameGPU{&free}} })
	if code, out := ask("GET", "/v1/policy", ""); code != 200 || !strings.Contains(out, `"unload_after_minutes":60`) {
		t.Fatalf("the setting: %d %s", code, out)
	}
	if code, out := ask("PUT", "/v1/policy", `{"unload_after_minutes": 3}`); code != 400 {
		t.Errorf("3 minutes: %d %s", code, out)
	}
	if code, out := ask("POST", "/v1/chat/completions", `{"model":"m.gguf"}`); code != 200 {
		t.Fatalf("a chat: %d %s", code, out)
	}
	if _, out := ask("GET", "/health", ""); strings.Contains(out, "model_stopped") {
		t.Errorf("while it runs: %s", out)
	}
	time.Sleep(6 * time.Second) // one look at a GPU with enough free memory
	free.Store(100)
	for deadline := time.Now().Add(30 * time.Second); ; time.Sleep(100 * time.Millisecond) {
		if _, out := ask("GET", "/health", ""); strings.Contains(out, `"model_stopped":"memory_needed"`) {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("the model was never stopped")
		}
	}
	free.Store(8000)
	if code, out := ask("POST", "/v1/chat/completions", `{}`); code != 200 || !strings.Contains(out, "m.gguf") {
		t.Errorf("the next request: %d %s", code, out)
	}
	if _, out := ask("GET", "/health", ""); strings.Contains(out, "model_stopped") {
		t.Errorf("it runs again: %s", out)
	}
}

// #173: whether the computer stays awake while the NODE works is a setting,
// and /health says whether the NODE keeps it awake now.
func TestStayingAwakeIsASetting(t *testing.T) {
	ask, _ := runningDaemon(t, t.TempDir(), &lateLog{}, func(*options) {})
	if code, out := ask("GET", "/v1/policy", ""); code != 200 || !strings.Contains(out, `"stay_awake":true`) {
		t.Fatalf("at first: %d %s", code, out)
	}
	if _, out := ask("GET", "/health", ""); !strings.Contains(out, `"keeps_awake":false`) {
		t.Errorf("without work: %s", out)
	}
	if code, out := ask("PUT", "/v1/policy", `{"stay_awake": false}`); code != 200 || !strings.Contains(out, `"stay_awake":false`) {
		t.Errorf("turned off: %d %s", code, out)
	}
	if code, out := ask("PUT", "/v1/policy", `{"stay_awake": "no"}`); code != 400 {
		t.Errorf("not a yes or no: %d %s", code, out)
	}
}
