package api

import (
	"errors"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
)

var digest = strings.Repeat("a", 64)

func TestCacheOnlyAsksTheCoordinatorAndNeverTheInternet(t *testing.T) {
	dl := &fakeDL{linked: true}
	ts := setupPolicyDL(t, storeWithSource(t, true, policy.SourceCache), dl)
	r, b := do(t, "POST", ts.URL+"/v1/models/download", `{"url":"https://h/x.gguf","filename":"x.gguf","sha256":"`+digest+`"}`, authed)
	if r.StatusCode != 202 {
		t.Fatalf("%d %s", r.StatusCode, b)
	}
	if want := (models.Request{Filename: "x.gguf", SHA256: digest, Coordinator: true}); dl.asked != want {
		t.Fatalf("asked for %+v", dl.asked)
	}
	if r, b := do(t, "POST", ts.URL+"/v1/models/download/j1/resume", "", authed); r.StatusCode != 202 {
		t.Fatalf("continue: %d %s", r.StatusCode, b)
	}
}

func TestADownloadCanBeForTheCoordinatorOnly(t *testing.T) {
	dl := &fakeDL{}
	ts := setupPolicyDL(t, storeWithSource(t, true, policy.SourceInternet), dl)
	body := `{"coordinator":true,"filename":"x.gguf","sha256":"` + digest + `"}`
	if r, b := do(t, "POST", ts.URL+"/v1/models/download", body, authed); r.StatusCode != 202 || !dl.asked.Coordinator {
		t.Fatalf("%d %s %+v", r.StatusCode, b, dl.asked)
	}
	dl.away = models.ErrNoCoordinator
	if r, b := do(t, "POST", ts.URL+"/v1/models/download", body, authed); r.StatusCode != 409 || !strings.Contains(b, "isn't connected") {
		t.Fatalf("%d %s", r.StatusCode, b)
	}
}

func TestTheCoordinatorsModelsAreListed(t *testing.T) {
	dl := &fakeDL{has: []coordlink.Model{{SHA256: digest, Filename: "x.gguf", Name: "X", Quant: "Q4", Licence: "MIT", Size: 5}}}
	ts := setupPolicyDL(t, storeWithSource(t, true, policy.SourceCatalogue), dl)
	at := ts.URL + "/v1/models/coordinator"
	want := `{"models":[{"sha256":"` + digest + `","filename":"x.gguf","name":"X","quant":"Q4","licence":"MIT","size_bytes":5}]}`
	if r, b := do(t, "GET", at, "", authed); r.StatusCode != 200 || strings.TrimSpace(b) != want {
		t.Fatalf("%d %s", r.StatusCode, b)
	}
	if r, _ := do(t, "GET", at, "", nil); r.StatusCode != 401 {
		t.Fatalf("without the token: %d", r.StatusCode)
	}
	dl.has = nil
	if _, b := do(t, "GET", at, "", authed); strings.TrimSpace(b) != `{"models":[]}` {
		t.Fatalf("none: %s", b)
	}
	dl.away = errors.New("the Coordinator didn't answer")
	if r, b := do(t, "GET", at, "", authed); r.StatusCode != 502 || !strings.Contains(b, "didn't answer") {
		t.Fatalf("away: %d %s", r.StatusCode, b)
	}
	dl.away = models.ErrNoCoordinator
	if r, _ := do(t, "GET", at, "", authed); r.StatusCode != 409 {
		t.Fatalf("on its own: %d", r.StatusCode)
	}
}
