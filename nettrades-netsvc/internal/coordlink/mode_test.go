package coordlink

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// modeServer answers heartbeats with the given body.
func modeServer(t *testing.T, answer *atomic.Value) *Heartbeater {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		a := answer.Load().(string)
		if a == "refuse" {
			w.WriteHeader(401)
			io.WriteString(w, `{"detail":"Unknown or revoked node"}`)
			return
		}
		io.WriteString(w, a)
	}))
	t.Cleanup(srv.Close)
	return &Heartbeater{
		Enrolment: Enrolment{CoordinatorURL: srv.URL, NodeKey: "nd-0123456789abcdef", Audience: "nettrades-coordinator", HeartbeatTokenSeconds: 60},
		Key:       vectorKey(), Client: srv.Client(), Interval: time.Hour,
		Body: func(context.Context) Beat { return Beat{} },
	}
}

// #185, ADR-045 decision 8: an enrolled NODE follows its Coordinator's
// mode. Before the first answer, and for anything it can't read, the mode
// is 100% Sovereign AI; a looser mode lapses without fresh answers.
func TestHeartbeaterFollowsTheCoordinatorsMode(t *testing.T) {
	var answer atomic.Value
	h := modeServer(t, &answer)
	now := time.Now()
	if m := h.Mode(now); m != ModeSovereign {
		t.Fatalf("before any answer: %q", m)
	}
	if st := h.Status(); st.OperationalMode != ModeSovereign || !st.Enrolled {
		t.Fatalf("status before any answer: %+v", st)
	}
	// The Launcher tells an enrolled NODE from one on its own by this field.
	if b, _ := json.Marshal(h.Status()); !strings.Contains(string(b), `"enrolled":true`) {
		t.Fatalf("status JSON %s", b)
	}

	answer.Store(`{"status":"ok","policy":{"operational_mode":"cloud"}}`)
	if err := h.Beat(context.Background()); err != nil {
		t.Fatal(err)
	}
	if m := h.Mode(time.Now()); m != ModeCloud {
		t.Fatalf("after cloud: %q", m)
	}
	if st := h.Status(); st.OperationalMode != ModeCloud || st.ModeFromCoordinator != ModeCloud || st.ModeReceivedAt.IsZero() {
		t.Fatalf("status %+v", st)
	}
	// Without fresh answers a looser mode lapses; refusals don't renew it.
	answer.Store("refuse")
	_ = h.Beat(context.Background())
	if m := h.Mode(time.Now().Add(ModeLapse - time.Minute)); m != ModeCloud {
		t.Fatalf("lapsed too early: %q", m)
	}
	if m := h.Mode(time.Now().Add(ModeLapse + time.Second)); m != ModeSovereign {
		t.Fatalf("did not lapse: %q", m)
	}

	for _, body := range []string{
		`{"status":"ok","policy":{"operational_mode":"turbo"}}`,
		`{"status":"ok"}`,
		`{"status":"ok","policy":{"operational_mode":"sovereign"}}`,
	} {
		answer.Store(`{"status":"ok","policy":{"operational_mode":"hybrid"}}`)
		if err := h.Beat(context.Background()); err != nil || h.Mode(time.Now()) != ModeHybrid {
			t.Fatalf("hybrid: %v %q", err, h.Mode(time.Now()))
		}
		answer.Store(body)
		if err := h.Beat(context.Background()); err != nil {
			t.Fatal(err)
		}
		if m := h.Mode(time.Now()); m != ModeSovereign {
			t.Errorf("%s gave %q, want sovereign", body, m)
		}
	}
	// Sovereign never lapses into anything looser.
	if m := h.Mode(time.Now().Add(24 * time.Hour)); m != ModeSovereign {
		t.Fatalf("sovereign later: %q", m)
	}
}
