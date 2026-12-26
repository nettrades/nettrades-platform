//go:build !windows

package main

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"os"
	"os/user"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/worker"
)

// beatLog is what the fake Coordinator heard, in order, with the time.
type beatLog struct {
	mu    sync.Mutex
	beats []struct {
		at       time.Time
		draining bool
		backends int
	}
}

func (l *beatLog) add(b coordlink.Beat) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.beats = append(l.beats, struct {
		at       time.Time
		draining bool
		backends int
	}{time.Now(), b.Draining, len(b.RPCBackends)})
}

func (l *beatLog) snapshot() []struct {
	at       time.Time
	draining bool
	backends int
} {
	l.mu.Lock()
	defer l.mu.Unlock()
	return append(l.beats[:0:0], l.beats...)
}

// workerAccount returns a folder for the fake rpc-server and the account it
// runs under. As root (a container, for example) the daemon never runs
// rpc-server as root, and the account the installer makes isn't there: the
// test then uses "nobody" and opens the folder for it.
func workerAccount(t *testing.T) (folder, account string) {
	t.Helper()
	folder = t.TempDir()
	if os.Geteuid() != 0 {
		return folder, worker.DefaultAccount
	}
	const unprivileged = "nobody"
	if _, err := user.Lookup(unprivileged); err != nil {
		t.Fatalf("this test needs the account %q when it runs as root: %v", unprivileged, err)
	}
	// t.TempDir makes a folder inside one of its own; both are for root only.
	for _, f := range []string{filepath.Dir(folder), folder} {
		if err := os.Chmod(f, 0o777); err != nil {
			t.Fatal(err)
		}
	}
	return folder, unprivileged
}

// The whole worker daemon, in process: a stop tells the Coordinator it is
// draining, keeps rpc-server running for --drain-seconds, and only then
// stops it. No ordinary heartbeat follows the draining one (#322).
func TestStoppingWorkerDrainsBeforeRPCServerStops(t *testing.T) {
	dir := t.TempDir()

	// A fake Coordinator on this computer (plain http is allowed only to
	// this computer). It records each heartbeat.
	var log beatLog
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/nodes/heartbeat" {
			http.NotFound(w, r)
			return
		}
		body, _ := io.ReadAll(r.Body)
		var b coordlink.Beat
		if err := json.Unmarshal(body, &b); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		log.add(b)
		io.WriteString(w, `{"status":"ok","policy":{"operational_mode":"sovereign"}}`)
	}))
	defer srv.Close()

	// The NODE's key, then its enrolment with that Coordinator.
	if _, err := coordlink.LoadOrCreateIdentity(dir); err != nil {
		t.Fatal(err)
	}
	if err := coordlink.SaveEnrolment(filepath.Join(dir, enrolmentFile), coordlink.Enrolment{
		CoordinatorURL: srv.URL, NodeKey: "nd-0123456789abcdef", Audience: coordlink.Audience,
		HeartbeatTokenSeconds: 60, EnrolledAt: time.Now().UTC(),
	}); err != nil {
		t.Fatal(err)
	}

	// A fake rpc-server: it names one graphics card, and writes "stopped" to its log when it gets
	// SIGTERM, so the test knows when it was stopped.
	rpcDir, account := workerAccount(t)
	rpcLog := filepath.Join(rpcDir, "rpc.log")
	rpcBin := filepath.Join(rpcDir, "rpc-server")
	script := "#!/bin/sh\nif [ \"$2\" = list ]; then echo 'available devices:' >&2; echo '  CUDA0: Test GPU (8192 MiB, 8000 MiB free)'; exit 1; fi\ntrap 'echo stopped >> \"$NT_TEST_RPC_LOG\"; exit 0' TERM\necho started >> \"$NT_TEST_RPC_LOG\"\nwhile :; do sleep 0.05; done\n"
	if err := os.WriteFile(rpcBin, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("NT_TEST_RPC_LOG", rpcLog)

	// The firewall rule needs root and nftables; the worker's own checks
	// are tested in firewall_test.go.
	old := firewallCheck
	firewallCheck = func(context.Context, netip.Addr, int, int) error { return nil }
	defer func() { firewallCheck = old }()

	const grace = 1
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() {
		done <- runDaemon(ctx, options{
			Addr: "127.0.0.1:0", DataDir: dir, TokenFile: filepath.Join(dir, "tok"), ServerBin: os.Args[0],
			ExtraEnv: []string{"NT_FAKE_LLAMA=1"}, Providers: []gpu.Provider{fakeGPU{}},
			Logf: t.Logf, Stdout: io.Discard,
			Role: "worker", RPCHost: "10.44.0.7", RPCPort: 50052, RPCBin: rpcBin,
			RPCAllow: "10.44.0.1", DrainSeconds: grace,
			RPCAccount: account,
		})
	}()

	// Wait until the Coordinator has heard of the worker's rpc-server.
	deadline := time.Now().Add(10 * time.Second)
	for {
		b := log.snapshot()
		if len(b) > 0 && b[len(b)-1].backends > 0 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("no heartbeat with rpc_backends; beats: %+v", b)
		}
		time.Sleep(20 * time.Millisecond)
	}

	stopAsked := time.Now()
	cancel()
	select {
	case err := <-done:
		if err != nil {
			t.Fatalf("daemon: %v", err)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("daemon did not stop")
	}

	beats := log.snapshot()
	last := beats[len(beats)-1]
	if !last.draining {
		t.Fatalf("the last heartbeat must be the draining one: %+v", beats)
	}
	for _, b := range beats[:len(beats)-1] {
		if b.draining {
			t.Fatalf("only one draining heartbeat, and it is the last: %+v", beats)
		}
	}
	if last.backends == 0 {
		t.Fatal("the draining heartbeat keeps the worker's addresses")
	}

	rl, err := os.ReadFile(rpcLog)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(rl), "stopped") {
		t.Fatalf("rpc-server was not stopped: %q", rl)
	}
	fi, err := os.Stat(rpcLog)
	if err != nil {
		t.Fatal(err)
	}
	// rpc-server got SIGTERM only after the draining heartbeat and the grace.
	stoppedAt := fi.ModTime()
	if stoppedAt.Before(last.at) {
		t.Fatalf("rpc-server stopped (%v) before the Coordinator was told (%v)", stoppedAt, last.at)
	}
	if stoppedAt.Sub(stopAsked) < grace*time.Second-50*time.Millisecond {
		t.Fatalf("rpc-server stopped %v after the stop was asked, want at least the %ds grace", stoppedAt.Sub(stopAsked), grace)
	}
}
