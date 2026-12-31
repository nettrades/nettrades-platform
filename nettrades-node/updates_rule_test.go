package main

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// #321: the organisation's rule for updates comes with the heartbeat, and is
// what the Launcher reads. A number that can't be is brought into its limits.
func TestTheRuleForUpdatesComesWithTheHeartbeat(t *testing.T) {
	dir := t.TempDir()
	coordinator := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/nodes/enrol" {
			w.WriteHeader(http.StatusCreated)
			_, _ = io.WriteString(w, `{"node_key":"nd-00000000000000aa","endpoint":"127.0.0.1","audience":"nettrades-coordinator","heartbeat_token_seconds":60}`)
			return
		}
		_, _ = io.WriteString(w, `{"status":"ok","policy":{"operational_mode":"sovereign","model_source":"catalogue","updates":{"by_themselves":true,"wait_days":99,"major":2}}}`)
	}))
	defer coordinator.Close()

	// A NODE on its own has no such rule.
	ask, stop := runningDaemon(t, dir, &lateLog{})
	if _, out := ask("GET", "/v1/policy", ""); strings.Contains(out, "by_themselves") {
		t.Errorf("a NODE alone has a rule: %s", out)
	}
	stop()

	if _, err := enrol(context.Background(), enrolOptions{Coordinator: coordinator.URL, TokenFile: "-", DataDir: dir, Hostname: "h"}, strings.NewReader("tok")); err != nil {
		t.Fatal(err)
	}
	ask, stop = runningDaemon(t, dir, &lateLog{})
	defer stop()
	want := `"updates":{"by_themselves":true,"wait_days":30,"major":2}`
	for deadline := time.Now().Add(10 * time.Second); ; time.Sleep(10 * time.Millisecond) {
		_, out := ask("GET", "/v1/policy", "")
		if strings.Contains(out, want) {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("the rule never came: %s", out)
		}
	}
}
