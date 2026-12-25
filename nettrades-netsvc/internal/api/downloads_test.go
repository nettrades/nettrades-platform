package api

import (
	"encoding/json"
	"errors"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/engine"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/policy"
)

func TestDownloadsCanBeListedPausedContinuedAndRemoved(t *testing.T) {
	ts, dl := setup(t, &fakeEngine{}, nil)
	dl.last = models.Job{ID: "j1", Filename: "x.gguf", State: models.StateRunning, Total: -1}
	r, b := do(t, "GET", ts.URL+"/v1/models/download", "", authed)
	var list struct {
		Downloads []models.Job `json:"downloads"`
		Free      int64        `json:"free_bytes"`
	}
	if err := json.Unmarshal([]byte(b), &list); err != nil || r.StatusCode != 200 ||
		len(list.Downloads) != 1 || list.Downloads[0].Filename != "x.gguf" || list.Free != 5<<30 {
		t.Fatalf("%d %s %v", r.StatusCode, b, err)
	}
	if r, b := do(t, "POST", ts.URL+"/v1/models/download/j1/pause", "", authed); r.StatusCode != 200 || !strings.Contains(b, `"state":"paused"`) {
		t.Errorf("pause: %d %s", r.StatusCode, b)
	}
	if r, b := do(t, "POST", ts.URL+"/v1/models/download/j1/resume", "", authed); r.StatusCode != 202 || !strings.Contains(b, `"state":"running"`) {
		t.Errorf("resume: %d %s", r.StatusCode, b)
	}
	if r, b := do(t, "DELETE", ts.URL+"/v1/models/download/j1", "", authed); r.StatusCode != 204 || b != "" {
		t.Errorf("remove: %d %s", r.StatusCode, b)
	}
	if got := strings.Join(dl.calls, ", "); got != "pause j1, resume j1, remove j1" {
		t.Errorf("calls: %s", got)
	}
	for err, code := range map[error]int{models.ErrNoSuchDownload: 404, models.ErrNotRunning: 409, models.ErrNotPausable: 409} {
		dl.err = err
		for _, c := range [][2]string{{"POST", "/pause"}, {"POST", "/resume"}, {"DELETE", ""}} {
			if r, b := do(t, c[0], ts.URL+"/v1/models/download/j1"+c[1], "", authed); r.StatusCode != code || !strings.Contains(b, err.Error()) {
				t.Errorf("%s %s with %v: %d %s", c[0], c[1], err, r.StatusCode, b)
			}
		}
	}
}

func TestCacheOnlyRefusesToContinueADownload(t *testing.T) {
	dl := &fakeDL{}
	ts := setupPolicyDL(t, storeWithSource(t, true, policy.SourceCache), dl)
	if r, b := do(t, "POST", ts.URL+"/v1/models/download/j1/resume", "", authed); r.StatusCode != 403 || !strings.Contains(b, "model cache") {
		t.Fatalf("%d %s", r.StatusCode, b)
	}
	// Stopping one is always possible.
	do(t, "POST", ts.URL+"/v1/models/download/j1/pause", "", authed)
	do(t, "DELETE", ts.URL+"/v1/models/download/j1", "", authed)
	if got := strings.Join(dl.calls, ", "); got != "pause j1, remove j1" {
		t.Errorf("calls: %s", got)
	}
}

func TestDeleteModel(t *testing.T) {
	fe := &fakeEngine{}
	ts, _ := setup(t, fe, nil)
	if r, b := do(t, "DELETE", ts.URL+"/v1/models/a.gguf", "", authed); r.StatusCode != 200 || fe.deleted != "a.gguf" ||
		!strings.Contains(b, `"deleted":"a.gguf"`) || !strings.Contains(b, `"freed_bytes":10`) {
		t.Fatalf("%d %s", r.StatusCode, b)
	}
	for err, code := range map[error]int{engine.ErrBadModelName: 404, engine.ErrNoSuchModel: 404, engine.ErrModelInUse: 409,
		engine.ErrClosed: 503, errors.New("permission denied"): 500} {
		fe.deleteErr = err
		if r, b := do(t, "DELETE", ts.URL+"/v1/models/a.gguf", "", authed); r.StatusCode != code {
			t.Errorf("%v: %d %s, want %d", err, r.StatusCode, b, code)
		}
	}
	// An escaped slash stays inside the name, which is then refused.
	fe.deleteErr = nil
	do(t, "DELETE", ts.URL+"/v1/models/..%2Fa.gguf", "", authed)
	if fe.deleted != "../a.gguf" {
		t.Errorf("the name must reach the engine's check unchanged, got %q", fe.deleted)
	}
}
