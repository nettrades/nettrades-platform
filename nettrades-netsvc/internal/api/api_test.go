package api

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/supervisor"
)

const tok = "test-token"

type fakeEngine struct {
	upstream  string
	cur       string
	ensureErr error
	asked     string
}

func (f *fakeEngine) Models() ([]engine.Model, error) {
	return []engine.Model{{Name: "a.gguf", Size: 10}}, nil
}
func (f *fakeEngine) Current() string { return f.cur }
func (f *fakeEngine) Ensure(_ context.Context, m string) (string, error) {
	f.asked = m
	return f.upstream, f.ensureErr
}
func (f *fakeEngine) Status() supervisor.Status {
	return supervisor.Status{State: supervisor.StateRunning}
}

type fakeDL struct{ last models.Job }

func (f *fakeDL) Start(_ context.Context, u, n, s string) (models.Job, error) {
	if !strings.HasPrefix(u, "https://") {
		return models.Job{}, io.ErrUnexpectedEOF
	}
	f.last = models.Job{ID: "j1", Filename: n, State: models.StateRunning}
	return f.last, nil
}
func (f *fakeDL) Get(id string) (models.Job, bool) { return f.last, id == "j1" }

func setup(t *testing.T, fe *fakeEngine, shut func()) (*httptest.Server, *fakeDL) {
	dl := &fakeDL{}
	h := New(Deps{
		Token: tok, Version: "t", Engine: fe, Downloads: dl,
		GPUs:     func(context.Context) gpu.Result { return gpu.Result{GPUs: []gpu.Info{{Vendor: "nvidia", Name: "X"}}} },
		Shutdown: shut,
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
	if r.StatusCode != 200 || !strings.Contains(b, `"status":"ok"`) {
		t.Fatal(r.StatusCode, b)
	}
}

func TestEveryV1RouteIsDefaultDeny(t *testing.T) {
	ts, _ := setup(t, &fakeEngine{}, nil)
	routes := [][2]string{
		{"GET", "/v1/gpus"}, {"GET", "/v1/models"}, {"POST", "/v1/models/download"},
		{"GET", "/v1/models/download/j1"}, {"POST", "/v1/chat/completions"}, {"POST", "/v1/shutdown"},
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
	if gotAuth.Load() != "" {
		t.Errorf("daemon token leaked to llama-server: %v", gotAuth.Load())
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
	fe.ensureErr = engine.ErrBadModelName
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"../x"}`, authed); r.StatusCode != 400 {
		t.Errorf("bad name: want 400, got %d", r.StatusCode)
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
	r, b := do(t, "POST", ts.URL+"/v1/models/download", `{"url":"https://h/x.gguf","filename":"x.gguf"}`, authed)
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
