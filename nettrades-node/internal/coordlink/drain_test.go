package coordlink

import (
	"context"
	"crypto/ed25519"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
)

// A GPU worker that is stopping sends one heartbeat with "draining": true,
// signed like every other, so the Coordinator stops sending it work (#322).
func TestDrainSendsOneSignedBeatMarkedDraining(t *testing.T) {
	key := vectorKey()
	var mu sync.Mutex
	var got []Beat
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		tok := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
		if err := verifyForTest(tok, body, key.Public().(ed25519.PublicKey), "nd-0123456789abcdef"); err != nil {
			http.Error(w, err.Error(), 401)
			return
		}
		var b Beat
		if err := json.Unmarshal(body, &b); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		mu.Lock()
		got = append(got, b)
		mu.Unlock()
		io.WriteString(w, `{"status":"ok"}`)
	}))
	defer srv.Close()
	h := &Heartbeater{
		Enrolment: Enrolment{CoordinatorURL: srv.URL, NodeKey: "nd-0123456789abcdef", Audience: "nettrades-coordinator", HeartbeatTokenSeconds: 60},
		Key:       key, Client: srv.Client(), Interval: time.Hour,
		Body: func(context.Context) Beat {
			return Beat{GPUCount: 2, RPCBackends: []string{"10.8.0.5:50052", "10.8.0.5:50053"}}
		},
	}
	if err := h.Beat(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := h.Drain(context.Background()); err != nil {
		t.Fatal(err)
	}
	mu.Lock()
	defer mu.Unlock()
	if len(got) != 2 {
		t.Fatalf("want 2 beats, got %d", len(got))
	}
	if got[0].Draining {
		t.Fatal("an ordinary beat must not be marked draining")
	}
	d := got[1]
	if !d.Draining {
		t.Fatal("the drain beat must be marked draining")
	}
	// The figures are the same as an ordinary beat's, so the Coordinator
	// keeps its record of the worker; only the flag changes.
	if d.GPUCount != 2 || len(d.RPCBackends) != 2 {
		t.Fatalf("drain beat lost the worker's figures: %+v", d)
	}
}

func TestDrainReportsARefusal(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(401)
		io.WriteString(w, `{"detail":"Unknown or revoked node"}`)
	}))
	defer srv.Close()
	h := &Heartbeater{
		Enrolment: Enrolment{CoordinatorURL: srv.URL, NodeKey: "nd-0123456789abcdef", Audience: "nettrades-coordinator", HeartbeatTokenSeconds: 60},
		Key:       vectorKey(), Client: srv.Client(),
		Body: func(context.Context) Beat { return Beat{} },
	}
	if err := h.Drain(context.Background()); err == nil || !strings.Contains(err.Error(), "revoked") {
		t.Fatalf("want the Coordinator's refusal, got %v", err)
	}
}

// Every beat during a pause says "draining", and the first one after it
// doesn't (#173).
func TestAPausedNodeGetsNoNewWork(t *testing.T) {
	var last atomic.Bool
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var b Beat
		_ = json.NewDecoder(r.Body).Decode(&b)
		last.Store(b.Draining)
		io.WriteString(w, `{"status":"ok"}`)
	}))
	defer srv.Close()
	store, err := policy.Open(t.TempDir(), true)
	if err != nil {
		t.Fatal(err)
	}
	h := &Heartbeater{
		Enrolment: Enrolment{CoordinatorURL: srv.URL, NodeKey: "nd-0123456789abcdef", Audience: "nettrades-coordinator", HeartbeatTokenSeconds: 60},
		Key:       vectorKey(), Client: srv.Client(), Body: func(context.Context) Beat { return Beat{} }, Policy: store,
	}
	for _, c := range []struct {
		until string
		want  bool
	}{{"", false}, {policy.UntilResumed, true}, {time.Now().Add(time.Hour).Format(time.RFC3339), true}, {time.Now().Add(-time.Hour).Format(time.RFC3339), false}} {
		if err := store.SetSettings(policy.Settings{PausedUntil: c.until}, time.Now()); err != nil {
			t.Fatal(err)
		}
		if err := h.Beat(t.Context()); err != nil || last.Load() != c.want {
			t.Errorf("%q: %v %v", c.until, last.Load(), err)
		}
	}
}
