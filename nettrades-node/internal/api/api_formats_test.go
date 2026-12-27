package api

import (
	"bufio"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
)

// #184: the OpenAI Responses and Anthropic Messages formats, served from
// the local models, each switchable; "stricter wins" for an enrolled NODE.

type upstreamSeen struct {
	path, auth, apiKey, body atomic.Value
}

func recordingUpstream(t *testing.T, seen *upstreamSeen) *httptest.Server {
	t.Helper()
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		seen.path.Store(r.URL.Path)
		seen.auth.Store(r.Header.Get("Authorization"))
		seen.apiKey.Store(r.Header.Get("X-Api-Key"))
		seen.body.Store(string(b))
		w.Header().Set("Content-Type", "application/json")
		io.WriteString(w, `{"ok":true}`)
	}))
	t.Cleanup(up.Close)
	return up
}

func setupPolicy(t *testing.T, fe *fakeEngine, store *policy.Store, keys Keys) *httptest.Server {
	t.Helper()
	h := New(Deps{
		Token: tok, Version: "t", Engine: fe, Downloads: &fakeDL{}, Keys: keys, Policy: store,
		GPUs: func(context.Context) gpu.Result { return gpu.Result{} },
	})
	ts := httptest.NewServer(h)
	t.Cleanup(ts.Close)
	return ts
}

func allFormats(t *testing.T, enrolled bool) *policy.Store {
	t.Helper()
	s, err := policy.Open(t.TempDir(), enrolled)
	if err != nil {
		t.Fatal(err)
	}
	if enrolled {
		if err := s.SetOrg(policy.Org{Mode: policy.ModeCloud, Formats: policy.Formats{ChatCompletions: true, Responses: true, Messages: true}, ReceivedAt: time.Now()}); err != nil {
			t.Fatal(err)
		}
	}
	if err := s.SetSettings(policy.Settings{Mode: policy.ModeSovereign, Formats: &policy.Formats{ChatCompletions: true, Responses: true, Messages: true}}, time.Now()); err != nil {
		t.Fatal(err)
	}
	return s
}

var formatRoutes = []struct{ path, body string }{
	{"/v1/responses", `{"model":"a.gguf","input":"hi","stream":true}`},
	{"/v1/messages", `{"model":"a.gguf","max_tokens":16,"messages":[{"role":"user","content":"hi"}]}`},
	{"/v1/messages/count_tokens", `{"model":"a.gguf","messages":[{"role":"user","content":"hi"}]}`},
}

func TestNewFormatsReachTheEngineUnchanged(t *testing.T) {
	var seen upstreamSeen
	up := recordingUpstream(t, &seen)
	fe := &fakeEngine{upstream: up.URL}
	ts := setupPolicy(t, fe, allFormats(t, false), nil)
	for _, rt := range formatRoutes {
		r, b := do(t, "POST", ts.URL+rt.path, rt.body, authed)
		if r.StatusCode != 200 {
			t.Fatalf("%s: %d %s", rt.path, r.StatusCode, b)
		}
		if seen.path.Load() != rt.path || seen.body.Load() != rt.body {
			t.Errorf("%s: upstream got %v %v", rt.path, seen.path.Load(), seen.body.Load())
		}
		if seen.auth.Load() != "Bearer upstream-key" {
			t.Errorf("%s: upstream auth %v", rt.path, seen.auth.Load())
		}
		if fe.asked != "a.gguf" {
			t.Errorf("%s: engine asked for %q", rt.path, fe.asked)
		}
	}
}

func TestNewFormatsStreamEventsAsTheyAreProduced(t *testing.T) {
	release := make(chan struct{})
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/event-stream")
		io.WriteString(w, "event: message_start\ndata: {}\n\n")
		w.(http.Flusher).Flush()
		select {
		case <-release:
		case <-time.After(5 * time.Second):
		}
		io.WriteString(w, "event: message_stop\ndata: {}\n\n")
	}))
	defer up.Close()
	ts := setupPolicy(t, &fakeEngine{upstream: up.URL}, allFormats(t, false), nil)
	for _, path := range []string{"/v1/messages", "/v1/responses"} {
		req, _ := http.NewRequest("POST", ts.URL+path, strings.NewReader(`{"model":"a.gguf","stream":true}`))
		req.Header.Set("Authorization", "Bearer "+tok)
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		rd := bufio.NewReader(resp.Body)
		got := make(chan string, 1)
		go func() {
			line, _ := rd.ReadString('\n')
			got <- line
		}()
		select {
		case line := <-got:
			if !strings.HasPrefix(line, "event: message_start") {
				t.Fatalf("%s: first line %q", path, line)
			}
		case <-time.After(3 * time.Second):
			t.Fatalf("%s: the first event was held back until the reply ended", path)
		}
		release <- struct{}{}
		rest, _ := io.ReadAll(rd)
		resp.Body.Close()
		if !strings.Contains(string(rest), "message_stop") {
			t.Fatalf("%s: rest %q", path, rest)
		}
	}
}

func TestNewFormatsNeedAuthentication(t *testing.T) {
	var seen upstreamSeen
	up := recordingUpstream(t, &seen)
	ts := setupPolicy(t, &fakeEngine{upstream: up.URL}, allFormats(t, false), nil)
	for _, rt := range formatRoutes {
		for _, hdr := range []map[string]string{nil, {"Authorization": "Bearer wrong"}, {"X-Api-Key": "wrong"}} {
			if r, _ := do(t, "POST", ts.URL+rt.path, rt.body, hdr); r.StatusCode != 401 {
				t.Errorf("%s %v: %d, want 401", rt.path, hdr, r.StatusCode)
			}
		}
	}
	if seen.path.Load() != nil {
		t.Fatal("an unauthenticated request reached the engine")
	}
}

// Anthropic's SDK sends its key in x-api-key. An application key with the
// inference scope works there; the engine never sees it.
func TestMessagesAcceptAnApplicationKeyInXAPIKey(t *testing.T) {
	var seen upstreamSeen
	up := recordingUpstream(t, &seen)
	keys, err := appkeys.Open(t.Context(), openDB(t), filepath.Join(t.TempDir(), "keys.json"))
	if err != nil {
		t.Fatal(err)
	}
	infer, _, err := keys.Create("sdk", []string{appkeys.ScopeInference}, nil)
	if err != nil {
		t.Fatal(err)
	}
	readOnly, _, err := keys.Create("ro", []string{appkeys.ScopeModelsRead}, nil)
	if err != nil {
		t.Fatal(err)
	}
	ts := setupPolicy(t, &fakeEngine{upstream: up.URL}, allFormats(t, false), keys)
	for _, rt := range formatRoutes {
		r, b := do(t, "POST", ts.URL+rt.path, rt.body, map[string]string{"X-Api-Key": infer, "Anthropic-Version": "2023-06-01"})
		if r.StatusCode != 200 {
			t.Fatalf("%s: %d %s", rt.path, r.StatusCode, b)
		}
		if seen.apiKey.Load() != "" || seen.auth.Load() != "Bearer upstream-key" {
			t.Fatalf("%s: the engine saw the client's key: %v / %v", rt.path, seen.apiKey.Load(), seen.auth.Load())
		}
		if r, _ := do(t, "POST", ts.URL+rt.path, rt.body, map[string]string{"Authorization": "Bearer " + readOnly}); r.StatusCode != 403 {
			t.Errorf("%s: a key without the inference scope got %d, want 403", rt.path, r.StatusCode)
		}
	}
	// Keys never reach the settings.
	if r, _ := do(t, "GET", ts.URL+"/v1/policy", "", map[string]string{"X-Api-Key": infer}); r.StatusCode != 403 {
		t.Errorf("GET /v1/policy with a key: %d, want 403", r.StatusCode)
	}
}

func TestAFormatSwitchedOffAnswers404(t *testing.T) {
	var seen upstreamSeen
	up := recordingUpstream(t, &seen)
	store, err := policy.Open(t.TempDir(), false) // defaults: Chat Completions only
	if err != nil {
		t.Fatal(err)
	}
	ts := setupPolicy(t, &fakeEngine{upstream: up.URL}, store, nil)
	for _, rt := range formatRoutes {
		if r, _ := do(t, "POST", ts.URL+rt.path, rt.body, authed); r.StatusCode != 404 {
			t.Errorf("%s: %d, want 404", rt.path, r.StatusCode)
		}
	}
	if seen.path.Load() != nil {
		t.Fatal("a switched-off format reached the engine")
	}
	// The person switches Messages on in the Launcher.
	r, b := do(t, "PUT", ts.URL+"/v1/policy", `{"operational_mode":"sovereign","api_formats":{"chat_completions":true,"responses":false,"messages":true}}`, authed)
	if r.StatusCode != 200 {
		t.Fatal(r.StatusCode, b)
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/messages", formatRoutes[1].body, authed); r.StatusCode != 200 {
		t.Errorf("messages after switching on: %d", r.StatusCode)
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/responses", formatRoutes[0].body, authed); r.StatusCode != 404 {
		t.Errorf("responses still off: %d", r.StatusCode)
	}
	// Chat Completions can be switched off too.
	do(t, "PUT", ts.URL+"/v1/policy", `{"operational_mode":"sovereign","api_formats":{"chat_completions":false,"responses":false,"messages":false}}`, authed)
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"a.gguf"}`, authed); r.StatusCode != 404 {
		t.Errorf("chat completions switched off: %d", r.StatusCode)
	}
}

func TestAnEnrolledNodeFollowsTheCoordinatorsFormats(t *testing.T) {
	var seen upstreamSeen
	up := recordingUpstream(t, &seen)
	store := allFormats(t, true)
	ts := setupPolicy(t, &fakeEngine{upstream: up.URL}, store, nil)
	if r, _ := do(t, "POST", ts.URL+"/v1/messages", formatRoutes[1].body, authed); r.StatusCode != 200 {
		t.Fatalf("before: %d", r.StatusCode)
	}
	// The Coordinator switches Messages off: it applies from the next request.
	if err := store.SetOrg(policy.Org{Mode: policy.ModeCloud, Formats: policy.Formats{ChatCompletions: true, Responses: true}, ReceivedAt: time.Now()}); err != nil {
		t.Fatal(err)
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/messages", formatRoutes[1].body, authed); r.StatusCode != 404 {
		t.Fatalf("after the Coordinator switched it off: %d", r.StatusCode)
	}
	// A local setting can't switch it back on.
	r, b := do(t, "PUT", ts.URL+"/v1/policy", `{"operational_mode":"sovereign","api_formats":{"chat_completions":true,"responses":true,"messages":true}}`, authed)
	if r.StatusCode != 409 || !strings.Contains(b, "set by your organisation") {
		t.Fatalf("loosening a format: %d %s", r.StatusCode, b)
	}
	// Nor loosen the mode beyond the Coordinator's.
	store.SetOrg(policy.Org{Mode: policy.ModeHybrid, Formats: policy.Formats{ChatCompletions: true}, ReceivedAt: time.Now()})
	r, b = do(t, "PUT", ts.URL+"/v1/policy", `{"operational_mode":"cloud","api_formats":{"chat_completions":true}}`, authed)
	if r.StatusCode != 409 || !strings.Contains(b, "set by your organisation") {
		t.Fatalf("loosening the mode: %d %s", r.StatusCode, b)
	}
	// GET shows what is in force and the organisation's values.
	r, b = do(t, "GET", ts.URL+"/v1/policy", "", authed)
	var eff policy.Effective
	if r.StatusCode != 200 || json.Unmarshal([]byte(b), &eff) != nil {
		t.Fatal(r.StatusCode, b)
	}
	if !eff.Enrolled || eff.Organisation == nil || eff.Organisation.Mode != policy.ModeHybrid || eff.Formats.Messages {
		t.Fatalf("effective = %+v", eff)
	}
}

func TestBadPolicySettingsAre400(t *testing.T) {
	ts := setupPolicy(t, &fakeEngine{}, allFormats(t, false), nil)
	for _, body := range []string{`not json`, `{"operational_mode":"open","api_formats":{}}`, `{"operational_mode":"sovereign","api_formats":{},"extra":1}`} {
		if r, _ := do(t, "PUT", ts.URL+"/v1/policy", body, authed); r.StatusCode != 400 {
			t.Errorf("%s: %d, want 400", body, r.StatusCode)
		}
	}
}

// Serving these formats makes no outbound connection: the daemon forwards
// only to the local engine on loopback, and refuses any other address.
func TestFormatsForwardOnlyToTheLocalEngine(t *testing.T) {
	for _, base := range []string{"http://192.0.2.10:8080", "https://api.example.com", "http://example.com:80"} {
		ts := setupPolicy(t, &fakeEngine{upstream: base}, allFormats(t, false), nil)
		for _, path := range []string{"/v1/chat/completions", "/v1/responses", "/v1/messages"} {
			r, b := do(t, "POST", ts.URL+path, `{"model":"a.gguf"}`, authed)
			if r.StatusCode != 502 || !strings.Contains(b, "local engine") {
				t.Errorf("%s via %s: %d %s", path, base, r.StatusCode, b)
			}
		}
	}
}

// Without a policy store (tests, or a daemon that couldn't open one), only
// Chat Completions is served, as before #184.
func TestWithoutAPolicyStoreOnlyChatCompletionsIsServed(t *testing.T) {
	var seen upstreamSeen
	up := recordingUpstream(t, &seen)
	ts := setupPolicy(t, &fakeEngine{upstream: up.URL}, nil, nil)
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"a.gguf"}`, authed); r.StatusCode != 200 {
		t.Fatalf("chat: %d", r.StatusCode)
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/messages", `{"model":"a.gguf"}`, authed); r.StatusCode != 404 {
		t.Fatalf("messages: %d", r.StatusCode)
	}
	if r, _ := do(t, "GET", ts.URL+"/v1/policy", "", authed); r.StatusCode != 501 {
		t.Fatalf("policy: %d", r.StatusCode)
	}
}
