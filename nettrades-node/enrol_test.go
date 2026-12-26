package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// fakeCoordinator answers /nodes/enrol for one token and counts heartbeats
// that carry a signed token.
func fakeCoordinator(t *testing.T, token string, beats *atomic.Int32) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/nodes/enrol":
			var req map[string]string
			_ = json.NewDecoder(r.Body).Decode(&req)
			if req["token"] != token || req["public_key"] == "" {
				w.WriteHeader(401)
				io.WriteString(w, `{"detail":"enrolment token is invalid, used or expired"}`)
				return
			}
			w.WriteHeader(201)
			io.WriteString(w, `{"node_key":"nd-00000000000000aa","endpoint":"127.0.0.1","audience":"nettrades-coordinator","heartbeat_token_seconds":60}`)
		case "/nodes/heartbeat":
			if strings.Count(strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer "), ".") != 2 {
				w.WriteHeader(401)
				return
			}
			beats.Add(1)
			io.WriteString(w, `{"status":"ok"}`)
		default:
			w.WriteHeader(404)
		}
	}))
	t.Cleanup(srv.Close)
	return srv
}

func TestEnrolReadsTheTokenFromStdinAndSavesTheEnrolment(t *testing.T) {
	var beats atomic.Int32
	srv := fakeCoordinator(t, "tok-123", &beats)
	dir := t.TempDir()
	var out bytes.Buffer
	code := enrolCmd([]string{"--coordinator", srv.URL, "--data-dir", dir, "--hostname", "rig-1"}, strings.NewReader("tok-123\n"), &out)
	if code != 0 {
		t.Fatalf("enrol exit %d", code)
	}
	if !strings.Contains(out.String(), `"node_key":"nd-00000000000000aa"`) {
		t.Fatalf("output = %s", out.String())
	}
	e, err := coordlink.LoadEnrolment(filepath.Join(dir, enrolmentFile))
	if err != nil || e.NodeKey != "nd-00000000000000aa" {
		t.Fatalf("saved enrolment: %+v %v", e, err)
	}
	b, _ := os.ReadFile(filepath.Join(dir, enrolmentFile))
	if strings.Contains(string(b), "tok-123") {
		t.Fatal("the enrolment token must not be stored")
	}
	// Enrolling again needs --force.
	if code := enrolCmd([]string{"--coordinator", srv.URL, "--data-dir", dir}, strings.NewReader("tok-123\n"), io.Discard); code == 0 {
		t.Fatal("a second enrolment without --force must be refused")
	}
}

func TestEnrolRefusesATokenOnTheCommandLine(t *testing.T) {
	if code := enrolCmd([]string{"--coordinator", "https://c.example.com", "tok-123"}, strings.NewReader(""), io.Discard); code != 2 {
		t.Fatalf("a token as an argument: want exit 2, got %d", code)
	}
}

func TestEnrolShowsTheCoordinatorsRefusal(t *testing.T) {
	var beats atomic.Int32
	srv := fakeCoordinator(t, "right", &beats)
	_, err := enrol(context.Background(), enrolOptions{Coordinator: srv.URL, TokenFile: "-", DataDir: t.TempDir(), Hostname: "h"},
		strings.NewReader("wrong\n"))
	if err == nil || !strings.Contains(err.Error(), "invalid, used or expired") {
		t.Fatalf("want the Coordinator's reason, got %v", err)
	}
}

func TestCoordinatorLinkSendsSignedHeartbeatsWhenEnrolled(t *testing.T) {
	var beats atomic.Int32
	srv := fakeCoordinator(t, "tok", &beats)
	dir := t.TempDir()
	gpus := func(context.Context) gpu.Result { return gpu.Result{} }
	if l, err := coordinatorLink(dir, gpus, nil); l != nil || err != nil {
		t.Fatalf("not enrolled: want no link and no error, got %v %v", l, err)
	}
	if _, err := enrol(context.Background(), enrolOptions{Coordinator: srv.URL, TokenFile: "-", DataDir: dir, Hostname: "h"},
		strings.NewReader("tok")); err != nil {
		t.Fatal(err)
	}
	l, err := coordinatorLink(dir, gpus, nil)
	if err != nil || l == nil {
		t.Fatalf("enrolled: %v %v", l, err)
	}
	l.Interval = 10 * time.Millisecond
	ctx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	defer cancel()
	l.Run(ctx)
	if beats.Load() < 2 {
		t.Fatalf("want heartbeats, got %d", beats.Load())
	}
}

func TestCoordinatorLinkRefusesAReplacedKey(t *testing.T) {
	var beats atomic.Int32
	srv := fakeCoordinator(t, "tok", &beats)
	dir := t.TempDir()
	if _, err := enrol(context.Background(), enrolOptions{Coordinator: srv.URL, TokenFile: "-", DataDir: dir, Hostname: "h"},
		strings.NewReader("tok")); err != nil {
		t.Fatal(err)
	}
	// The key is lost: the enrolment can't be used any more.
	matches, _ := filepath.Glob(filepath.Join(dir, "node-identity.*"))
	for _, m := range matches {
		os.Remove(m)
	}
	if l, err := coordinatorLink(dir, func(context.Context) gpu.Result { return gpu.Result{} }, nil); l != nil || err == nil || !strings.Contains(err.Error(), "enrol again") {
		t.Fatalf("want an error asking to enrol again, got %v %v", l, err)
	}
}

func TestRunArgsForTheWorkerRole(t *testing.T) {
	if _, err := parseRunArgs([]string{"--role", "worker"}); err == nil {
		t.Fatal("a worker without --rpc-host must be refused")
	}
	if _, err := parseRunArgs([]string{"--role", "spoke"}); err == nil {
		t.Fatal("an unknown role must be refused")
	}
	o, err := parseRunArgs([]string{"--role", "worker", "--rpc-host", "10.8.0.5"})
	if err != nil || o.RPCPort != 50052 || o.RPCAccount != "nettrades-rpc" || o.RPCBin == "" {
		t.Fatalf("worker defaults: %+v %v", o, err)
	}
	if o, err := parseRunArgs(nil); err != nil || o.Role != "node" {
		t.Fatalf("default role: %+v %v", o, err)
	}
}

func TestWorkerNeverStartsOnEveryInterface(t *testing.T) {
	o := options{RPCBin: "rpc-server", RPCHost: "0.0.0.0", RPCPort: 50052, RPCAccount: "nettrades-rpc"}
	if w, err := startWorkers(context.Background(), o, gpu.Result{}, t.Logf); err == nil || w != nil || !strings.Contains(err.Error(), "one address only") {
		t.Fatalf("0.0.0.0 must be refused before anything starts: %v", err)
	}
}

// #192: a Coordinator on another computer is reached over TLS only, and
// the Coordinator's authority comes with the token as one join token
// ("nte2.<token>.<authority>").
func TestEnrolNeedsAJoinTokenForHTTPS(t *testing.T) {
	_, err := enrol(context.Background(), enrolOptions{Coordinator: "https://127.0.0.1:1", TokenFile: "-", DataDir: t.TempDir(), Hostname: "h"},
		strings.NewReader("plain-token\n"))
	if err == nil || !strings.Contains(err.Error(), "join token") {
		t.Fatalf("a token without the authority for https: %v", err)
	}
	// A malformed join token is refused, not sent as a plain token.
	_, err = enrol(context.Background(), enrolOptions{Coordinator: "https://127.0.0.1:1", TokenFile: "-", DataDir: t.TempDir(), Hostname: "h"},
		strings.NewReader("nte2.tok.zz\n"))
	if err == nil || !strings.Contains(err.Error(), "join token") {
		t.Fatalf("a malformed join token: %v", err)
	}
}

// A join token carries the Coordinator's authority (about 600 characters,
// more with long names), so it is read whole; anything far longer is not a
// token and is refused.
func TestReadEnrolTokenReadsAWholeJoinToken(t *testing.T) {
	long := "nte2.tok." + strings.Repeat("A", 3000)
	got, err := readEnrolToken("-", strings.NewReader(long+"\n"))
	if err != nil || got != long {
		t.Fatalf("a %d-character join token was not read whole: %d characters, %v", len(long), len(got), err)
	}
	if _, err := readEnrolToken("-", strings.NewReader(strings.Repeat("A", 10000)+"\n")); err == nil {
		t.Error("a 10000-character line was accepted as a token")
	}
}
