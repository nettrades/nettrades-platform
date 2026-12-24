package api

import (
	"context"
	"encoding/json"
	"errors"
	"net/http/httptest"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/admission"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/engine"
)

// #102: a model the memory check refuses answers 409 with the figures, on
// every inference route, so the Launcher and applications see the same
// answer; GET /v1/models/fit gives the check's result without loading.

func refusal() admission.Result {
	return admission.Check(admission.Input{
		Setting: admission.Balanced, Offload: true,
		GPUs:       []admission.GPU{{Name: "GPU 0", FreeMiB: 4096}},
		ReserveMiB: 1024, SystemFreeBytes: 2 << 30, SystemCapBytes: 8 << 30,
		ModelBytes: 20 << 30,
	})
}

func TestARefusedModelAnswers409WithTheFigures(t *testing.T) {
	fe := &fakeEngine{upstream: "http://127.0.0.1:1", ensureErr: refusal().Err()}
	ts, _ := setup(t, fe, nil)
	r, b := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"a.gguf","messages":[]}`, authed)
	if r.StatusCode != 409 {
		t.Fatalf("status %d: %s", r.StatusCode, b)
	}
	var got struct {
		Error struct {
			Message string `json:"message"`
			Code    int    `json:"code"`
			Type    string `json:"type"`
		} `json:"error"`
		Memory admission.Result `json:"memory"`
	}
	if err := json.Unmarshal([]byte(b), &got); err != nil {
		t.Fatal(err)
	}
	if got.Error.Type != "insufficient_memory" || got.Memory.Verdict != admission.Refused ||
		got.Memory.NeededBytes != 20<<30 || got.Memory.AvailableBytes != 5<<30 || got.Error.Message == "" {
		t.Fatalf("body = %s", b)
	}
}

func TestOtherLoadErrorsAreNotReportedAsMemory(t *testing.T) {
	fe := &fakeEngine{upstream: "http://127.0.0.1:1", ensureErr: errors.New("boom")}
	ts, _ := setup(t, fe, nil)
	if r, b := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"a.gguf"}`, authed); r.StatusCode != 502 {
		t.Fatalf("status %d: %s", r.StatusCode, b)
	}
}

func setupFit(t *testing.T, fit func(context.Context, string) (admission.Result, error)) *httptest.Server {
	h := New(Deps{Token: tok, Version: "t", Engine: &fakeEngine{}, Downloads: &fakeDL{}, Fit: fit})
	ts := httptest.NewServer(h)
	t.Cleanup(ts.Close)
	return ts
}

func TestFitReportsTheCheckWithoutLoading(t *testing.T) {
	var asked string
	ts := setupFit(t, func(_ context.Context, m string) (admission.Result, error) {
		asked = m
		return refusal(), nil
	})
	r, b := do(t, "GET", ts.URL+"/v1/models/fit?model=a.gguf", "", authed)
	if r.StatusCode != 200 || asked != "a.gguf" {
		t.Fatalf("status %d asked %q: %s", r.StatusCode, asked, b)
	}
	var res admission.Result
	json.Unmarshal([]byte(b), &res)
	if res.Verdict != admission.Refused {
		t.Fatalf("body %s", b)
	}
	if r, _ := do(t, "GET", ts.URL+"/v1/models/fit", "", authed); r.StatusCode != 400 {
		t.Errorf("no model: %d", r.StatusCode)
	}
	if r, _ := do(t, "GET", ts.URL+"/v1/models/fit?model=a.gguf", "", nil); r.StatusCode != 401 {
		t.Errorf("no token: %d", r.StatusCode)
	}
}

func TestFitErrors(t *testing.T) {
	ts := setupFit(t, func(context.Context, string) (admission.Result, error) {
		return admission.Result{}, engine.ErrNoSuchModel
	})
	if r, _ := do(t, "GET", ts.URL+"/v1/models/fit?model=x.gguf", "", authed); r.StatusCode != 404 {
		t.Errorf("unknown model: %d", r.StatusCode)
	}
	ts = setupFit(t, func(context.Context, string) (admission.Result, error) {
		return admission.Result{}, engine.ErrBadModelName
	})
	if r, _ := do(t, "GET", ts.URL+"/v1/models/fit?model=..%2Fx", "", authed); r.StatusCode != 400 {
		t.Errorf("bad name: %d", r.StatusCode)
	}
	ts = setupFit(t, nil)
	if r, _ := do(t, "GET", ts.URL+"/v1/models/fit?model=a.gguf", "", authed); r.StatusCode != 501 {
		t.Errorf("no check available: %d", r.StatusCode)
	}
}
