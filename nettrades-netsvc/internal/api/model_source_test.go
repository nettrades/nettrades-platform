package api

import (
	"context"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/policy"
)

// #310: with the organisation's model source set to cache, the daemon
// refuses every download from the internet itself, so a page or script
// that skips the Launcher's check gets nothing either. /v1/policy reports
// the source in force.

func storeWithSource(t *testing.T, enrolled bool, src string) *policy.Store {
	t.Helper()
	s, err := policy.Open(t.TempDir(), enrolled)
	if err != nil {
		t.Fatal(err)
	}
	if enrolled {
		if err := s.SetOrg(policy.Org{Mode: policy.ModeSovereign, Formats: policy.DefaultFormats(), ModelSource: src, ReceivedAt: time.Now()}); err != nil {
			t.Fatal(err)
		}
	}
	return s
}

const dlBody = `{"url":"https://h/x.gguf","filename":"x.gguf","sha256":"","allow_unverified":true}`

func TestCacheOnlyRefusesDownloadsFromTheInternet(t *testing.T) {
	dl := &fakeDL{}
	ts := setupPolicyDL(t, storeWithSource(t, true, policy.SourceCache), dl)
	r, b := do(t, "POST", ts.URL+"/v1/models/download", dlBody, authed)
	if r.StatusCode != 403 || !strings.Contains(b, "organisation") || !strings.Contains(b, "model cache") {
		t.Fatalf("cache only: %d %s", r.StatusCode, b)
	}
	if dl.last.ID != "" {
		t.Fatal("the download started")
	}
	_, b = do(t, "GET", ts.URL+"/v1/policy", "", authed)
	if !strings.Contains(b, `"model_source":"cache"`) {
		t.Fatalf("policy: %s", b)
	}
}

func TestOtherSourcesStillDownload(t *testing.T) {
	for _, c := range []struct {
		enrolled bool
		src      string
	}{{false, ""}, {true, policy.SourceCatalogue}, {true, policy.SourceInternet}} {
		dl := &fakeDL{}
		ts := setupPolicyDL(t, storeWithSource(t, c.enrolled, c.src), dl)
		if r, b := do(t, "POST", ts.URL+"/v1/models/download", dlBody, authed); r.StatusCode != 202 {
			t.Fatalf("%+v: %d %s", c, r.StatusCode, b)
		}
		want := c.src
		if !c.enrolled {
			want = policy.SourceInternet
		}
		if _, b := do(t, "GET", ts.URL+"/v1/policy", "", authed); !strings.Contains(b, `"model_source":"`+want+`"`) {
			t.Fatalf("%+v policy: %s", c, b)
		}
	}
}

func setupPolicyDL(t *testing.T, store *policy.Store, dl *fakeDL) *httptest.Server {
	t.Helper()
	h := New(Deps{
		Token: tok, Version: "t", Engine: &fakeEngine{}, Downloads: dl, Policy: store,
		GPUs: func(context.Context) gpu.Result { return gpu.Result{} },
	})
	ts := httptest.NewServer(h)
	t.Cleanup(ts.Close)
	return ts
}
