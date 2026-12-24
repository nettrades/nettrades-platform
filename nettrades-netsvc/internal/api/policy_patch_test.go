package api

import (
	"encoding/json"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/policy"
)

// putPolicy sends a PUT /v1/policy body and returns the status and the
// answer decoded as the effective policy.
func putPolicyBody(t *testing.T, url, body string) (int, policy.Effective) {
	t.Helper()
	r, b := do(t, "PUT", url+"/v1/policy", body, authed)
	var eff policy.Effective
	if r.StatusCode == 200 {
		if err := json.Unmarshal([]byte(b), &eff); err != nil {
			t.Fatalf("PUT %s: %v in %s", body, err, b)
		}
	}
	return r.StatusCode, eff
}

// A body that names one field changes that field only: the other formats
// and the mode keep their values.
func TestAPartialPolicyBodyChangesOnlyTheFieldsItNames(t *testing.T) {
	dir := t.TempDir()
	store, err := policy.Open(dir, false)
	if err != nil {
		t.Fatal(err)
	}
	ts := setupPolicy(t, &fakeEngine{}, store, nil)
	if code, _ := putPolicyBody(t, ts.URL, `{"operational_mode":"hybrid","api_formats":{"chat_completions":true,"responses":false,"messages":true}}`); code != 200 {
		t.Fatal(code)
	}

	code, eff := putPolicyBody(t, ts.URL, `{"api_formats":{"responses":true}}`)
	if code != 200 {
		t.Fatal(code)
	}
	want := policy.Formats{ChatCompletions: true, Responses: true, Messages: true}
	if eff.Formats != want || eff.Mode != policy.ModeHybrid || eff.Local.Mode != policy.ModeHybrid {
		t.Fatalf("after naming only responses: %+v", eff)
	}

	code, eff = putPolicyBody(t, ts.URL, `{"operational_mode":"cloud"}`)
	if code != 200 || eff.Mode != policy.ModeCloud || eff.Formats != want {
		t.Fatalf("after naming only the mode: %d %+v", code, eff)
	}

	// An empty body changes nothing.
	code, eff = putPolicyBody(t, ts.URL, `{}`)
	if code != 200 || eff.Mode != policy.ModeCloud || eff.Formats != want {
		t.Fatalf("after an empty body: %d %+v", code, eff)
	}
	// The change is kept across a restart.
	again, err := policy.Open(dir, false)
	if err != nil {
		t.Fatal(err)
	}
	if got := again.Settings(); got.Mode != policy.ModeCloud || got.Formats == nil || *got.Formats != want {
		t.Fatalf("after reopening: %+v", got)
	}
}

// A standalone NODE with no local formats yet starts from the defaults
// (Chat Completions only), so switching one format on leaves Chat
// Completions on.
func TestAPartialBodyOnTheDefaultsKeepsChatCompletionsOn(t *testing.T) {
	store, err := policy.Open(t.TempDir(), false)
	if err != nil {
		t.Fatal(err)
	}
	ts := setupPolicy(t, &fakeEngine{}, store, nil)
	code, eff := putPolicyBody(t, ts.URL, `{"api_formats":{"messages":true}}`)
	want := policy.Formats{ChatCompletions: true, Messages: true}
	if code != 200 || eff.Formats != want || eff.Mode != policy.ModeSovereign {
		t.Fatalf("%d %+v", code, eff)
	}
}

// null, and "" for the mode, removes a local limit: an enrolled NODE then
// follows its Coordinator for that setting.
func TestNullRemovesALocalLimit(t *testing.T) {
	ts := setupPolicy(t, &fakeEngine{}, allFormats(t, true), nil) // Coordinator: cloud, all formats
	if code, _ := putPolicyBody(t, ts.URL, `{"operational_mode":"sovereign","api_formats":{"messages":false}}`); code != 200 {
		t.Fatal(code)
	}
	code, eff := putPolicyBody(t, ts.URL, `{"operational_mode":null}`)
	if code != 200 || eff.Local.Mode != "" || eff.Mode != policy.ModeCloud || eff.Formats.Messages {
		t.Fatalf("null mode: %d %+v", code, eff)
	}
	if code, _ := putPolicyBody(t, ts.URL, `{"operational_mode":"hybrid"}`); code != 200 {
		t.Fatal(code)
	}
	code, eff = putPolicyBody(t, ts.URL, `{"operational_mode":""}`)
	if code != 200 || eff.Local.Mode != "" || eff.Mode != policy.ModeCloud {
		t.Fatalf(`"" mode: %d %+v`, code, eff)
	}
	code, eff = putPolicyBody(t, ts.URL, `{"api_formats":null}`)
	all := policy.Formats{ChatCompletions: true, Responses: true, Messages: true}
	if code != 200 || eff.Local.Formats != nil || eff.Formats != all {
		t.Fatalf("null formats: %d %+v", code, eff)
	}
}

// With a format the Coordinator switched off, the person can still change
// the others: only what the body switches on is checked against the
// Coordinator's limit.
func TestAnEnrolledNodeChangesOneFormatWhileAnotherIsLocked(t *testing.T) {
	store := allFormats(t, true)
	if err := store.SetOrg(policy.Org{Mode: policy.ModeCloud, Formats: policy.Formats{ChatCompletions: true, Responses: true}, ReceivedAt: time.Now()}); err != nil {
		t.Fatal(err)
	}
	ts := setupPolicy(t, &fakeEngine{}, store, nil)
	code, eff := putPolicyBody(t, ts.URL, `{"api_formats":{"responses":false}}`)
	if code != 200 {
		t.Fatalf("switching responses off: %d", code)
	}
	if want := (policy.Formats{ChatCompletions: true}); eff.Formats != want {
		t.Fatalf("in force: %+v, want %+v", eff.Formats, want)
	}
	// Switching the locked one on is still refused, and nothing changes.
	if code, _ := putPolicyBody(t, ts.URL, `{"api_formats":{"responses":true,"messages":true}}`); code != 409 {
		t.Fatalf("switching a locked format on: %d, want 409", code)
	}
	if got := store.Settings(); got.Formats == nil || got.Formats.Responses {
		t.Fatalf("a refused body changed the settings: %+v", got)
	}
	// Loosening the mode beyond the Coordinator's is refused too.
	store.SetOrg(policy.Org{Mode: policy.ModeHybrid, Formats: policy.Formats{ChatCompletions: true, Responses: true}, ReceivedAt: time.Now()})
	if code, _ := putPolicyBody(t, ts.URL, `{"operational_mode":"cloud"}`); code != 409 {
		t.Fatalf("loosening the mode: %d, want 409", code)
	}
}

func TestBadPartialPolicyBodiesAre400(t *testing.T) {
	ts := setupPolicy(t, &fakeEngine{}, allFormats(t, false), nil)
	for _, body := range []string{
		`{"api_formats":{"responses":"yes"}}`,
		`{"api_formats":{"responses":null}}`,
		`{"api_formats":{"other":true}}`,
		`{"api_formats":[]}`,
		`{"api_formats":true}`,
		`{"operational_mode":3}`,
		`{"operational_mode":"open"}`,
		`{"extra":1}`,
		`[]`,
		`null`,
		`{"api_formats":{"responses":true}} {"x":1}`,
	} {
		if code, _ := putPolicyBody(t, ts.URL, body); code != 400 {
			t.Errorf("%s: %d, want 400", body, code)
		}
	}
}
