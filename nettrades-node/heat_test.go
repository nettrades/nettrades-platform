package main

import (
	"context"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// warmGPU is a card whose temperature the test changes.
type warmGPU struct{ degrees *atomic.Int64 }

func (warmGPU) Name() string { return "fake" }
func (g warmGPU) Query(context.Context) ([]gpu.Info, error) {
	return []gpu.Info{{Vendor: "nvidia", Name: "Test GPU", VRAMTotalMiB: 8192, VRAMFreeMiB: 8000, TempC: float64(g.degrees.Load())}}, nil
}

// #173: the limit is a setting. Above it nobody gets a new answer, and the
// refusal says why and when it goes on, which happens by itself.
func TestTheTemperatureLimit(t *testing.T) {
	dir := t.TempDir()
	putModels(t, dir+"/models", map[string]string{"m.gguf": "x"})
	var degrees atomic.Int64
	degrees.Store(78)
	ask, _ := runningDaemon(t, dir, &lateLog{}, func(o *options) { o.Providers = []gpu.Provider{warmGPU{&degrees}} })
	if code, out := ask("GET", "/v1/policy", ""); code != 200 || !strings.Contains(out, `"temperature_limit":85`) {
		t.Fatalf("at first: %d %s", code, out)
	}
	for _, bad := range []string{"59", "86", "70.5", `"70"`} {
		if code, out := ask("PUT", "/v1/policy", `{"temperature_limit": `+bad+`}`); code != 400 {
			t.Errorf("%s: %d %s", bad, code, out)
		}
	}
	chat := func() (int, string) { return ask("POST", "/v1/chat/completions", `{"model":"m.gguf"}`) }
	if code, out := chat(); code != 200 {
		t.Fatalf("below the limit: %d %s", code, out)
	}
	if code, out := ask("PUT", "/v1/policy", `{"temperature_limit": 75}`); code != 200 || !strings.Contains(out, `"temperature_limit":75`) {
		t.Fatalf("75: %d %s", code, out)
	}
	health := func(what string, want bool) {
		t.Helper()
		for deadline := time.Now().Add(30 * time.Second); ; time.Sleep(100 * time.Millisecond) {
			_, out := ask("GET", "/health", "")
			if strings.Contains(out, `"too_hot":{"degrees":78,"limit":75}`) == want && strings.Contains(out, "too_hot") == want {
				return
			}
			if time.Now().After(deadline) {
				t.Fatalf("%s: %s", what, out)
			}
		}
	}
	health("too hot", true)
	if code, out := chat(); code != 503 || !strings.Contains(out, "too hot (78 °C; the limit is 75 °C)") || !strings.Contains(out, "65 °C") {
		t.Errorf("above the limit: %d %s", code, out)
	}
	degrees.Store(65)
	health("cool again", false)
	if code, out := chat(); code != 200 {
		t.Errorf("cool again: %d %s", code, out)
	}
}
