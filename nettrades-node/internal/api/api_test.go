package api

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/selling"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/supervisor"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgconf"
)

const tok = "test-token"

type fakeEngine struct {
	upstream  string
	cur       string
	ensureErr error
	asked     string
	unloadErr error
	unloads   int
	deleted   string
	deleteErr error
}

func (f *fakeEngine) Models() ([]engine.Model, error) {
	return []engine.Model{
		{Name: "a.gguf", Size: 10},
		{Name: "t.gguf", Size: 20, ContextLength: 32768, ToolCalls: true, Thinking: "off"},
	}, nil
}
func (f *fakeEngine) Current() string { return f.cur }
func (f *fakeEngine) Ensure(_ context.Context, m string) (string, error) {
	f.asked = m
	return f.upstream, f.ensureErr
}
func (f *fakeEngine) UpstreamKey() string { return "upstream-key" }
func (f *fakeEngine) Unload(context.Context) (string, error) {
	f.unloads++
	name := f.cur
	if f.unloadErr == nil {
		f.cur = ""
	}
	return name, f.unloadErr
}

func (f *fakeEngine) Delete(_ context.Context, m string) (int64, error) {
	f.deleted = m
	return 10, f.deleteErr
}

func (f *fakeEngine) Status() supervisor.Status {
	return supervisor.Status{State: supervisor.StateRunning}
}

type fakeDL struct {
	last   models.Job
	asked  models.Request // of the last Start
	has    []coordlink.Model
	away   error // why the Coordinator doesn't answer
	linked bool
	calls  []string // "pause j1", "resume j1", "remove j1"
	err    error    // what those three answer
}

func (f *fakeDL) List() []models.Job { return []models.Job{f.last} }
func (f *fakeDL) Free() int64        { return 5 << 30 }
func (f *fakeDL) Pause(_ context.Context, id string) (models.Job, error) {
	f.calls = append(f.calls, "pause "+id)
	return models.Job{ID: id, State: models.StatePaused, Resumable: true}, f.err
}
func (f *fakeDL) Resume(_ context.Context, id string) (models.Job, error) {
	f.calls = append(f.calls, "resume "+id)
	return models.Job{ID: id, State: models.StateRunning}, f.err
}
func (f *fakeDL) Remove(_ context.Context, id string) error {
	f.calls = append(f.calls, "remove "+id)
	return f.err
}

func (f *fakeDL) Connected() bool                                   { return f.linked }
func (f *fakeDL) Offers(context.Context) ([]coordlink.Model, error) { return f.has, f.away }

func (f *fakeDL) Start(_ context.Context, r models.Request) (models.Job, error) {
	f.asked = r
	if r.Coordinator && f.away != nil {
		return models.Job{}, f.away
	}
	if !r.Coordinator && !strings.HasPrefix(r.URL, "https://") {
		return models.Job{}, io.ErrUnexpectedEOF
	}
	f.last = models.Job{ID: "j1", Filename: r.Filename, State: models.StateRunning}
	return f.last, nil
}

type fakeWG struct {
	installed *wgconf.Config
	calls     []string
}

func (f *fakeWG) Status() (any, error) {
	f.calls = append(f.calls, "status")
	return map[string]string{"state": "running"}, nil
}
func (f *fakeWG) Install(c wgconf.Config) error {
	f.installed = &c
	f.calls = append(f.calls, "install")
	return nil
}
func (f *fakeWG) Start() error                     { f.calls = append(f.calls, "start"); return nil }
func (f *fakeWG) Stop() error                      { f.calls = append(f.calls, "stop"); return nil }
func (f *fakeWG) Uninstall() error                 { f.calls = append(f.calls, "uninstall"); return nil }
func (f *fakeDL) Get(id string) (models.Job, bool) { return f.last, id == "j1" }

func setup(t *testing.T, fe *fakeEngine, shut func()) (*httptest.Server, *fakeDL) {
	return setupWG(t, fe, shut, nil)
}

func setupWG(t *testing.T, fe *fakeEngine, shut func(), wg WireGuard) (*httptest.Server, *fakeDL) {
	dl := &fakeDL{}
	h := New(Deps{
		Token: tok, Version: "t", Engine: fe, Downloads: dl, WireGuard: wg,
		HealthInfo: map[string]any{"token_backend": "file"},
		GPUs:       func(context.Context) gpu.Result { return gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", Name: "X"}}} },
		Shutdown:   shut,
	})
	ts := httptest.NewServer(h)
	t.Cleanup(ts.Close)
	return ts, dl
}

func do(t *testing.T, method, url, body string, hdr map[string]string) (*http.Response, string) {
	t.Helper()
	req, _ := http.NewRequest(method, url, strings.NewReader(body))
	for k, v := range hdr {
		req.Header.Set(k, v)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(resp.Body)
	return resp, string(b)
}

var authed = map[string]string{"Authorization": "Bearer " + tok}

func TestHealthNeedsNoToken(t *testing.T) {
	ts, _ := setup(t, &fakeEngine{}, nil)
	r, b := do(t, "GET", ts.URL+"/health", "", nil)
	if r.StatusCode != 200 || !strings.Contains(b, `"status":"ok"`) || !strings.Contains(b, `"token_backend":"file"`) {
		t.Fatal(r.StatusCode, b)
	}
}

func TestEveryV1RouteIsDefaultDeny(t *testing.T) {
	ts, _ := setup(t, &fakeEngine{}, nil)
	routes := [][2]string{
		{"GET", "/v1/gpus"}, {"GET", "/v1/models"}, {"POST", "/v1/models/download"},
		{"GET", "/v1/models/download"}, {"POST", "/v1/models/download/j1/pause"},
		{"POST", "/v1/models/download/j1/resume"}, {"DELETE", "/v1/models/download/j1"},
		{"DELETE", "/v1/models/a.gguf"},
		{"GET", "/v1/models/download/j1"}, {"POST", "/v1/chat/completions"}, {"POST", "/v1/shutdown"},
		{"POST", "/v1/models/unload"}, {"GET", "/v1/keys"}, {"POST", "/v1/keys"}, {"DELETE", "/v1/keys/x"},
		{"GET", "/v1/selling/eligibility"},
		{"GET", "/v1/anything-new"},
	}
	for _, rt := range routes {
		for name, hdr := range map[string]map[string]string{
			"no token": nil, "wrong token": {"Authorization": "Bearer nope"}, "basic": {"Authorization": "Basic " + tok},
		} {
			r, _ := do(t, rt[0], ts.URL+rt[1], "{}", hdr)
			if r.StatusCode != 401 {
				t.Errorf("%s %s with %s: want 401, got %d", rt[0], rt[1], name, r.StatusCode)
			}
		}
	}
}

func TestOriginAndHostRejected(t *testing.T) {
	ts, _ := setup(t, &fakeEngine{}, nil)
	h := map[string]string{"Authorization": "Bearer " + tok, "Origin": "https://evil.example"}
	if r, _ := do(t, "GET", ts.URL+"/v1/gpus", "", h); r.StatusCode != 403 {
		t.Errorf("Origin must be refused, got %d", r.StatusCode)
	}
	req, _ := http.NewRequest("GET", ts.URL+"/v1/gpus", nil)
	req.Host = "evil.example"
	req.Header.Set("Authorization", "Bearer "+tok)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != 403 {
		t.Errorf("non-loopback Host must be refused (DNS rebinding), got %d", resp.StatusCode)
	}
}

func TestGPUsAndModels(t *testing.T) {
	ts, _ := setup(t, &fakeEngine{}, nil)
	_, b := do(t, "GET", ts.URL+"/v1/gpus", "", authed)
	if !strings.Contains(b, `"vendor":"nvidia"`) {
		t.Errorf("gpus body: %s", b)
	}
	_, b = do(t, "GET", ts.URL+"/v1/models", "", authed)
	if !strings.Contains(b, `"object":"list"`) || !strings.Contains(b, `"id":"a.gguf"`) {
		t.Errorf("models body: %s", b)
	}
	// #184: capabilities, for editors choosing models for agent mode. An
	// unknown context length is left out rather than shown as 0.
	var list struct {
		Data []map[string]any `json:"data"`
	}
	if err := json.Unmarshal([]byte(b), &list); err != nil || len(list.Data) != 2 {
		t.Fatalf("models body: %s", b)
	}
	if _, ok := list.Data[0]["context_length"]; ok {
		t.Errorf("unknown context length shown: %v", list.Data[0])
	}
	caps, _ := list.Data[1]["capabilities"].(map[string]any)
	if _, ok := list.Data[0]["thinking"]; ok || list.Data[1]["thinking"] != "off" {
		t.Errorf("thinking: %v, %v", list.Data[0]["thinking"], list.Data[1]["thinking"])
	}
	if list.Data[1]["context_length"] != float64(32768) || caps["tool_calling"] != true || caps["vision"] != false {
		t.Errorf("capabilities: %v", list.Data[1])
	}
}

func TestChatForwardsBodyAndStripsToken(t *testing.T) {
	var gotAuth, gotBody atomic.Value
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		gotAuth.Store(r.Header.Get("Authorization"))
		gotBody.Store(string(b))
		w.Header().Set("Content-Type", "text/event-stream")
		io.WriteString(w, "data: {\"x\":1}\n\n")
	}))
	defer up.Close()
	fe := &fakeEngine{upstream: up.URL}
	ts, _ := setup(t, fe, nil)
	body := `{"model":"a.gguf","messages":[{"role":"user","content":"hi"}],"stream":true}`
	r, b := do(t, "POST", ts.URL+"/v1/chat/completions", body, authed)
	if r.StatusCode != 200 || !strings.Contains(b, "data:") {
		t.Fatal(r.StatusCode, b)
	}
	if fe.asked != "a.gguf" {
		t.Errorf("engine asked for %q", fe.asked)
	}
	if gotBody.Load() != body {
		t.Errorf("upstream body = %v", gotBody.Load())
	}
	if gotAuth.Load() != "Bearer upstream-key" {
		t.Errorf("llama-server must get its own key, never the daemon token: %v", gotAuth.Load())
	}
}

func TestChatErrors(t *testing.T) {
	fe := &fakeEngine{}
	ts, _ := setup(t, fe, nil)
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"messages":[]}`, authed); r.StatusCode != 409 {
		t.Errorf("no model anywhere: want 409, got %d", r.StatusCode)
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `not json`, authed); r.StatusCode != 400 {
		t.Errorf("bad json: want 400, got %d", r.StatusCode)
	}
	fe.ensureErr = engine.ErrNoSuchModel
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"gone.gguf"}`, authed); r.StatusCode != 404 {
		t.Errorf("missing model must be 404 (never substituted), got %d", r.StatusCode)
	}
	_, body := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"gone.gguf"}`, authed)
	for _, want := range []string{`"code":"model_not_found"`, "gone.gguf", "a.gguf, t.gguf"} {
		if !strings.Contains(strings.ReplaceAll(string(body), `": `, `":`), want) {
			t.Errorf("the answer for a missing model lacks %s: %s", want, body)
		}
	}
	fe.ensureErr = engine.ErrBadModelName
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"../x"}`, authed); r.StatusCode != 400 {
		t.Errorf("bad name: want 400, got %d", r.StatusCode)
	}
}

// The engine stops as soon as the caller hangs up, streamed or not.
func TestTheEngineStopsWhenTheCallerLeaves(t *testing.T) {
	for _, stream := range []string{"true", "false"} {
		asked, stopped := make(chan struct{}), make(chan struct{})
		up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			_, _ = io.ReadAll(r.Body)
			if stream == "true" {
				_, _ = io.WriteString(w, "data: {}\n\n")
				w.(http.Flusher).Flush()
			}
			close(asked)
			<-r.Context().Done()
			close(stopped)
		}))
		ts, _ := setup(t, &fakeEngine{upstream: up.URL}, nil)
		ctx, leave := context.WithCancel(context.Background())
		body := strings.NewReader(`{"model":"a.gguf","messages":[],"stream":` + stream + `}`)
		req, err := http.NewRequestWithContext(ctx, "POST", ts.URL+"/v1/chat/completions", body)
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Authorization", authed["Authorization"])
		go func() {
			if resp, err := http.DefaultClient.Do(req); err == nil {
				_, _ = io.Copy(io.Discard, resp.Body)
				resp.Body.Close()
			}
		}()
		<-asked
		leave()
		select {
		case <-stopped:
		case <-time.After(10 * time.Second):
			t.Fatalf("stream=%s: the engine still works for a caller who left", stream)
		}
		up.Close()
	}
}

func TestChatUsesCurrentModelWhenOmitted(t *testing.T) {
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "{}") }))
	defer up.Close()
	fe := &fakeEngine{upstream: up.URL, cur: "cur.gguf"}
	ts, _ := setup(t, fe, nil)
	do(t, "POST", ts.URL+"/v1/chat/completions", `{"messages":[]}`, authed)
	if fe.asked != "cur.gguf" {
		t.Errorf("asked %q", fe.asked)
	}
}

func TestDownloadValidationAndStatus(t *testing.T) {
	ts, _ := setup(t, &fakeEngine{}, nil)
	r, b := do(t, "POST", ts.URL+"/v1/models/download", `{"url":"https://h/x.gguf","filename":"x.gguf","sha256":"","allow_unverified":true}`, authed)
	if r.StatusCode != 202 || !strings.Contains(b, `"id":"j1"`) {
		t.Fatal(r.StatusCode, b)
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/models/download", `{"url":"http://h/x","filename":"x.gguf"}`, authed); r.StatusCode != 400 {
		t.Errorf("rejected start must be 400, got %d", r.StatusCode)
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/models/download", `{"url":"https://h/x","filename":"x.gguf","extra":1}`, authed); r.StatusCode != 400 {
		t.Errorf("unknown fields must be 400, got %d", r.StatusCode)
	}
	if r, _ := do(t, "GET", ts.URL+"/v1/models/download/j1", "", authed); r.StatusCode != 200 {
		t.Errorf("status: %d", r.StatusCode)
	}
	if r, _ := do(t, "GET", ts.URL+"/v1/models/download/zzz", "", authed); r.StatusCode != 404 {
		t.Errorf("unknown job: %d", r.StatusCode)
	}
}

func TestShutdownCallsBackAfterAnswering(t *testing.T) {
	called := make(chan struct{})
	ts, _ := setup(t, &fakeEngine{}, func() { close(called) })
	r, _ := do(t, "POST", ts.URL+"/v1/shutdown", "", authed)
	if r.StatusCode != 202 {
		t.Fatal(r.StatusCode)
	}
	<-called
}

func TestListenRefusesNonLoopback(t *testing.T) {
	for _, a := range []string{"0.0.0.0:0", ":0", "192.168.1.5:0", "[::]:0", "example.com:80", "nonsense"} {
		if l, err := Listen(a); err == nil {
			l.Close()
			t.Errorf("Listen(%q) must fail", a)
		}
	}
	for _, a := range []string{"127.0.0.1:0", "localhost:0"} {
		l, err := Listen(a)
		if err != nil {
			t.Errorf("Listen(%q): %v", a, err)
			continue
		}
		if !strings.HasPrefix(l.Addr().String(), "127.0.0.1:") {
			t.Errorf("bound to %s", l.Addr())
		}
		l.Close()
	}
}

func TestChatBodyTooLargeIs413(t *testing.T) {
	ts, _ := setup(t, &fakeEngine{cur: "a.gguf"}, nil)
	big := `{"model":"a.gguf","x":"` + strings.Repeat("a", maxChatBody) + `"}`
	if r, b := do(t, "POST", ts.URL+"/v1/chat/completions", big, authed); r.StatusCode != 413 {
		t.Errorf("want 413, got %d %s", r.StatusCode, b[:min(len(b), 100)])
	}
}

func TestUnknownV1PathIs404JSONAfterAuth(t *testing.T) {
	ts, _ := setup(t, &fakeEngine{}, nil)
	r, b := do(t, "GET", ts.URL+"/v1/nope", "", authed)
	if r.StatusCode != 404 || r.Header.Get("Content-Type") != "application/json" || !strings.Contains(b, `"error"`) {
		t.Errorf("want JSON 404, got %d %q %s", r.StatusCode, r.Header.Get("Content-Type"), b)
	}
	if r, _ := do(t, "GET", ts.URL+"/v1/nope", "", nil); r.StatusCode != 401 {
		t.Errorf("unknown paths must still require the token first, got %d", r.StatusCode)
	}
}

func TestShuttingDownIs503(t *testing.T) {
	fe := &fakeEngine{ensureErr: engine.ErrClosed}
	ts, _ := setup(t, fe, nil)
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"a.gguf"}`, authed); r.StatusCode != 503 {
		t.Errorf("want 503, got %d", r.StatusCode)
	}
}

const wgKey = "YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWE="

func TestWireGuardNotAvailableIs501(t *testing.T) {
	ts, _ := setup(t, &fakeEngine{}, nil)
	for _, rt := range [][2]string{{"GET", "/v1/wireguard"}, {"POST", "/v1/wireguard/start"}, {"POST", "/v1/wireguard/install"}} {
		if r, _ := do(t, rt[0], ts.URL+rt[1], "{}", authed); r.StatusCode != 501 {
			t.Errorf("%s %s: want 501, got %d", rt[0], rt[1], r.StatusCode)
		}
	}
}

// A NODE without administrator rights shows how the connection is. To change
// it, the answer names the command.
func TestWireGuardWithoutTheRightsIs403(t *testing.T) {
	ts, _ := setupWG(t, &fakeEngine{}, nil, noRightsWG{})
	good := `{"private_key":"` + wgKey + `","peer_public_key":"` + wgKey + `","address":"10.8.0.2/32","allowed_ips":"10.8.0.0/24","endpoint":"vpn.example.com:51820"}`
	for _, a := range [][2]string{{"install", good}, {"start", ""}, {"stop", ""}, {"uninstall", ""}} {
		r, b := do(t, "POST", ts.URL+"/v1/wireguard/"+a[0], a[1], authed)
		if r.StatusCode != 403 || !strings.Contains(b, "sudo") {
			t.Errorf("%s: %d %s", a[0], r.StatusCode, b)
		}
	}
	if r, _ := do(t, "GET", ts.URL+"/v1/wireguard", "", authed); r.StatusCode != 200 {
		t.Errorf("status: %d", r.StatusCode)
	}
}

type noRightsWG struct{}

func (noRightsWG) no() error                     { return fmt.Errorf("%w: sudo x", ErrNeedsAdministrator) }
func (noRightsWG) Status() (any, error)          { return map[string]bool{"installed": true}, nil }
func (w noRightsWG) Install(wgconf.Config) error { return w.no() }
func (w noRightsWG) Start() error                { return w.no() }
func (w noRightsWG) Stop() error                 { return w.no() }
func (w noRightsWG) Uninstall() error            { return w.no() }

func TestWireGuardRoutes(t *testing.T) {
	wg := &fakeWG{}
	ts, _ := setupWG(t, &fakeEngine{}, nil, wg)
	if r, _ := do(t, "GET", ts.URL+"/v1/wireguard", "", nil); r.StatusCode != 401 {
		t.Errorf("wireguard must need the token, got %d", r.StatusCode)
	}
	good := `{"private_key":"` + wgKey + `","peer_public_key":"` + wgKey + `","address":"10.8.0.2/32","allowed_ips":"10.8.0.0/24","endpoint":"vpn.example.com:51820"}`
	if r, b := do(t, "POST", ts.URL+"/v1/wireguard/install", good, authed); r.StatusCode != 200 {
		t.Fatalf("install: %d %s", r.StatusCode, b)
	}
	if wg.installed == nil || wg.installed.Endpoint != "vpn.example.com:51820" {
		t.Errorf("config not passed through: %+v", wg.installed)
	}
	inj := strings.Replace(good, `10.8.0.2/32`, `10.8.0.2/32\nPostUp = calc.exe`, 1)
	wg.installed = nil
	if r, _ := do(t, "POST", ts.URL+"/v1/wireguard/install", inj, authed); r.StatusCode != 400 || wg.installed != nil {
		t.Errorf("injected config must be refused before reaching the backend: %d", r.StatusCode)
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/wireguard/install", `{"private_key":"x","extra":1}`, authed); r.StatusCode != 400 {
		t.Errorf("unknown fields: %d", r.StatusCode)
	}
	for _, a := range []string{"start", "stop", "uninstall"} {
		if r, _ := do(t, "POST", ts.URL+"/v1/wireguard/"+a, "", authed); r.StatusCode != 200 {
			t.Errorf("%s: %d", a, r.StatusCode)
		}
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/wireguard/explode", "", authed); r.StatusCode != 404 {
		t.Errorf("unknown action: %d", r.StatusCode)
	}
	if r, _ := do(t, "GET", ts.URL+"/v1/wireguard", "", authed); r.StatusCode != 200 {
		t.Errorf("status: %d", r.StatusCode)
	}
}

// Launcher retest A4: stop the loaded model.
func TestUnloadModel(t *testing.T) {
	fe := &fakeEngine{cur: "a.gguf"}
	ts, _ := setup(t, fe, nil)
	auth := map[string]string{"Authorization": "Bearer " + tok}
	r, body := do(t, "POST", ts.URL+"/v1/models/unload", "", auth)
	if r.StatusCode != 200 || !strings.Contains(body, `"unloaded":"a.gguf"`) || fe.unloads != 1 {
		t.Fatalf("unload: %d %s (calls %d)", r.StatusCode, body, fe.unloads)
	}
	r, body = do(t, "POST", ts.URL+"/v1/models/unload", "", auth)
	if r.StatusCode != 200 || !strings.Contains(body, `"unloaded":null`) {
		t.Fatalf("unload with nothing loaded: %d %s", r.StatusCode, body)
	}
	if r, _ := do(t, "GET", ts.URL+"/v1/models/unload", "", auth); r.StatusCode != 405 && r.StatusCode != 404 {
		t.Errorf("GET must not unload: %d", r.StatusCode)
	}
	fe.cur, fe.unloadErr = "b.gguf", engine.ErrClosed
	if r, _ := do(t, "POST", ts.URL+"/v1/models/unload", "", auth); r.StatusCode != 503 {
		t.Errorf("shutting down: want 503, got %d", r.StatusCode)
	}
}

// setupSelling starts a server whose selling check is fn (nil: none wired).
func setupSelling(t *testing.T, fn func(context.Context) selling.Decision, timeout time.Duration) *httptest.Server {
	t.Helper()
	h := New(Deps{
		Token: tok, Version: "t", Engine: &fakeEngine{}, Downloads: &fakeDL{},
		GPUs:    func(context.Context) gpu.Result { return gpu.Result{} },
		Selling: fn, SellingTimeout: timeout,
	})
	ts := httptest.NewServer(h)
	t.Cleanup(ts.Close)
	return ts
}

// eligibility calls the endpoint and decodes the answer.
func eligibility(t *testing.T, ts *httptest.Server) selling.Decision {
	t.Helper()
	r, b := do(t, "GET", ts.URL+"/v1/selling/eligibility", "", authed)
	if r.StatusCode != 200 {
		t.Fatalf("want 200, got %d: %s", r.StatusCode, b)
	}
	var d selling.Decision
	if err := json.Unmarshal([]byte(b), &d); err != nil {
		t.Fatalf("bad JSON %q: %v", b, err)
	}
	if !strings.Contains(b, `"can_sell":`) || !strings.Contains(b, `"supported":`) {
		t.Fatalf("can_sell and supported must always be present: %s", b)
	}
	return d
}

func codes(d selling.Decision) []string {
	out := []string{}
	for _, r := range d.Reasons {
		out = append(out, r.Code)
	}
	return out
}

func TestSellingEligibilityReportsEveryReason(t *testing.T) {
	want := selling.Decision{Reasons: []selling.Reason{
		{Code: selling.ReasonGPUNotTested, Message: "a"},
		{Code: selling.ReasonNotDedicated, Message: "b"},
	}}
	ts := setupSelling(t, func(context.Context) selling.Decision { return want }, 0)
	got := eligibility(t, ts)
	if got.CanSell || strings.Join(codes(got), ",") != "gpu_not_tested,not_dedicated" {
		t.Fatalf("want every reason and can_sell false, got %+v", got)
	}
}

// Each way the check can fail to finish gives "can't be sold", never "can".
func TestSellingEligibilityFailsClosed(t *testing.T) {
	cases := map[string]func(context.Context) selling.Decision{
		"not wired": nil,
		"panics":    func(context.Context) selling.Decision { panic("boom") },
		"too slow": func(ctx context.Context) selling.Decision {
			// Ignores ctx on purpose, to show the handler doesn't wait.
			time.Sleep(2 * time.Second)
			return selling.Decision{CanSell: true}
		},
	}
	for name, fn := range cases {
		t.Run(name, func(t *testing.T) {
			ts := setupSelling(t, fn, 100*time.Millisecond)
			got := eligibility(t, ts)
			if got.CanSell || got.Supported || strings.Join(codes(got), ",") != selling.ReasonCheckFailed {
				t.Fatalf("want only check_failed and can_sell false, got %+v", got)
			}
		})
	}
}
