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

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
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

// #184: the answer's policy also carries the API formats and the lapse
// time. The heartbeater records the whole policy in the store, which keeps
// it across restarts; an answer without formats (an older Coordinator)
// gives the default formats.
func TestHeartbeaterRecordsTheCoordinatorsPolicy(t *testing.T) {
	var answer atomic.Value
	h := modeServer(t, &answer)
	store, err := policy.Open(t.TempDir(), true)
	if err != nil {
		t.Fatal(err)
	}
	h.Policy = store

	answer.Store(`{"status":"ok","policy":{"operational_mode":"hybrid","api_formats":{"chat_completions":true,"responses":false,"messages":true},"mode_lapse_seconds":120}}`)
	if err := h.Beat(context.Background()); err != nil {
		t.Fatal(err)
	}
	e := store.Effective(time.Now())
	if e.Organisation == nil || e.Organisation.Mode != ModeHybrid ||
		e.Organisation.Formats != (policy.Formats{ChatCompletions: true, Messages: true}) {
		t.Fatalf("organisation = %+v", e.Organisation)
	}
	// The status shows the mode in force: a stricter local setting wins.
	if st := h.Status(); st.OperationalMode != ModeHybrid {
		t.Fatalf("status mode = %q", st.OperationalMode)
	}
	if err := store.SetSettings(policy.Settings{Mode: ModeSovereign}, time.Now()); err != nil {
		t.Fatal(err)
	}
	if st := h.Status(); st.OperationalMode != ModeSovereign || st.ModeFromCoordinator != ModeHybrid {
		t.Fatalf("status with a stricter local setting = %+v", st)
	}
	// The Coordinator's lapse time applies.
	if m := h.Mode(time.Now().Add(3 * time.Minute)); m != ModeSovereign {
		t.Fatalf("mode after the Coordinator's lapse time: %q", m)
	}

	answer.Store(`{"status":"ok","policy":{"operational_mode":"cloud"}}`)
	if err := h.Beat(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got := store.Effective(time.Now()).Organisation.Formats; got != policy.DefaultFormats() {
		t.Fatalf("formats without api_formats = %+v", got)
	}
}

// #310: the answer's policy carries the model source. An unknown value is
// cache only. An answer without it (a Coordinator from before #310) is the
// Coordinator's default, the catalogue, as missing api_formats are the
// default formats.
func TestHeartbeaterRecordsTheModelSource(t *testing.T) {
	var answer atomic.Value
	h := modeServer(t, &answer)
	store, err := policy.Open(t.TempDir(), true)
	if err != nil {
		t.Fatal(err)
	}
	h.Policy = store
	for _, c := range []struct{ answer, want string }{
		{`{"status":"ok","policy":{"operational_mode":"sovereign","model_source":"internet"}}`, policy.SourceInternet},
		{`{"status":"ok","policy":{"operational_mode":"sovereign","model_source":"cache"}}`, policy.SourceCache},
		{`{"status":"ok","policy":{"operational_mode":"sovereign","model_source":"everything"}}`, policy.SourceCache},
		{`{"status":"ok","policy":{"operational_mode":"sovereign","model_source":""}}`, policy.SourceCache},
		{`{"status":"ok","policy":{"operational_mode":"sovereign"}}`, policy.SourceCatalogue},
	} {
		answer.Store(c.answer)
		if err := h.Beat(context.Background()); err != nil {
			t.Fatal(err)
		}
		if got := store.Effective(time.Now()).ModelSource; got != c.want {
			t.Fatalf("%s: model source %q, want %q", c.answer, got, c.want)
		}
	}
}

// #644: the answer's policy carries the rule for the chats saved on this
// computer. One without it comes from a Coordinator that has no such rule. A
// rule that this version doesn't understand removes nothing.
func TestHeartbeaterRecordsTheRuleForChats(t *testing.T) {
	var answer atomic.Value
	h := modeServer(t, &answer)
	store, err := policy.Open(t.TempDir(), true)
	if err != nil {
		t.Fatal(err)
	}
	h.Policy = store
	unknown := policy.KnownChats(nil)
	for _, c := range []struct {
		chats string
		want  policy.ChatRule
	}{
		{``, policy.FreeChats()},
		{`,"chats":{"keep_days":10,"delete_days":30,"people_delete":"list","unrecorded":true,"hold":false}`,
			policy.ChatRule{KeepDays: 10, DeleteDays: 30, PeopleDelete: "list", Unrecorded: true}},
		{`,"chats":{"delete_days":1,"people_delete":"yes","hold":true}`,
			policy.ChatRule{DeleteDays: 1, PeopleDelete: "yes", Hold: true}},
		{`,"chats":{"delete_days":1,"people_delete":"sometimes"}`, unknown},
		{`,"chats":{"delete_days":-1,"people_delete":"yes"}`, unknown},
		{`,"chats":{}`, unknown},
	} {
		answer.Store(`{"status":"ok","policy":{"operational_mode":"sovereign"` + c.chats + `}}`)
		if err := h.Beat(context.Background()); err != nil {
			t.Fatal(err)
		}
		if got := store.Effective(time.Now()).Organisation.Chats; got != c.want {
			t.Errorf("%q: %+v, want %+v", c.chats, got, c.want)
		}
	}
}
