package api

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// setupKeys starts a server with a real key store in a temporary folder,
// and a fake llama-server for chat.
func setupKeys(t *testing.T) (*httptest.Server, *appkeys.Store) {
	t.Helper()
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, `{"choices":[]}`)
	}))
	t.Cleanup(up.Close)
	store, err := appkeys.Open(t.Context(), openDB(t), filepath.Join(t.TempDir(), "keys.json"))
	if err != nil {
		t.Fatal(err)
	}
	h := New(Deps{
		Token: tok, Version: "t", Engine: &fakeEngine{upstream: up.URL, cur: "a.gguf"}, Downloads: &fakeDL{},
		GPUs: func(context.Context) gpu.Result { return gpu.Result{} },
		Keys: store,
	})
	ts := httptest.NewServer(h)
	t.Cleanup(ts.Close)
	return ts, store
}

func bearer(k string) map[string]string { return map[string]string{"Authorization": "Bearer " + k} }

func TestAppKeyReachesOnlyInferenceAndModelList(t *testing.T) {
	ts, store := setupKeys(t)
	key, _, err := store.Create("editor", []string{appkeys.ScopeInference, appkeys.ScopeModelsRead}, nil)
	if err != nil {
		t.Fatal(err)
	}
	if r, b := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"a.gguf","messages":[]}`, bearer(key)); r.StatusCode != 200 {
		t.Fatalf("chat with a valid key: want 200, got %d %s", r.StatusCode, b)
	}
	if r, b := do(t, "GET", ts.URL+"/v1/models", "", bearer(key)); r.StatusCode != 200 {
		t.Fatalf("models with a valid key: want 200, got %d %s", r.StatusCode, b)
	}
	// Administration routes are for the Launcher's token only.
	admin := [][2]string{
		{"POST", "/v1/models/download"}, {"GET", "/v1/models/download/j1"}, {"POST", "/v1/models/unload"},
		{"GET", "/v1/models/download"}, {"POST", "/v1/models/download/j1/pause"},
		{"POST", "/v1/models/download/j1/resume"}, {"DELETE", "/v1/models/download/j1"},
		{"DELETE", "/v1/models/a.gguf"},
		{"POST", "/v1/shutdown"}, {"GET", "/v1/wireguard"}, {"POST", "/v1/wireguard/install"},
		{"POST", "/v1/wireguard/stop"}, {"GET", "/v1/gpus"}, {"GET", "/v1/selling/eligibility"},
		{"GET", "/v1/keys"}, {"POST", "/v1/keys"}, {"DELETE", "/v1/keys/x"}, {"GET", "/v1/anything-new"},
	}
	for _, rt := range admin {
		if r, _ := do(t, rt[0], ts.URL+rt[1], "{}", bearer(key)); r.StatusCode != 403 {
			t.Errorf("%s %s with an application key: want 403, got %d", rt[0], rt[1], r.StatusCode)
		}
	}
}

func TestAppKeyWithoutTheScopeIsRefused(t *testing.T) {
	ts, store := setupKeys(t)
	key, _, _ := store.Create("lister", []string{appkeys.ScopeModelsRead}, nil)
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"a.gguf"}`, bearer(key)); r.StatusCode != 403 {
		t.Fatalf("chat without the inference scope: want 403, got %d", r.StatusCode)
	}
}

func TestRevokedExpiredAndUnknownKeysGet401(t *testing.T) {
	ts, store := setupKeys(t)
	revoked, rk, _ := store.Create("old", []string{appkeys.ScopeInference}, nil)
	if err := store.Revoke(rk.ID); err != nil {
		t.Fatal(err)
	}
	past := time.Now().Add(-time.Hour)
	expired, _, _ := store.Create("expired", []string{appkeys.ScopeInference}, &past)
	for name, k := range map[string]string{
		"revoked": revoked, "expired": expired, "unknown": "ntk_" + strings.Repeat("B", 43),
	} {
		r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"a.gguf"}`, bearer(k))
		if r.StatusCode != 401 {
			t.Errorf("%s key: want 401, got %d", name, r.StatusCode)
		}
	}
}

func TestLauncherManagesKeys(t *testing.T) {
	ts, _ := setupKeys(t)
	// Create: the key is in the answer once.
	r, b := do(t, "POST", ts.URL+"/v1/keys", `{"name":"editor","scopes":["inference"]}`, authed)
	if r.StatusCode != 201 {
		t.Fatalf("create: want 201, got %d %s", r.StatusCode, b)
	}
	var created struct {
		Key  string      `json:"key"`
		Info appkeys.Key `json:"info"`
	}
	if err := json.Unmarshal([]byte(b), &created); err != nil || !strings.HasPrefix(created.Key, "ntk_") {
		t.Fatalf("create answer %q: %v", b, err)
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"a.gguf"}`, bearer(created.Key)); r.StatusCode != 200 {
		t.Fatalf("the new key must work, got %d", r.StatusCode)
	}
	// List: names and last 4, never the key or its hash.
	r, b = do(t, "GET", ts.URL+"/v1/keys", "", authed)
	if r.StatusCode != 200 || !strings.Contains(b, `"editor"`) || strings.Contains(b, created.Key) || strings.Contains(b, "sha256") {
		t.Fatalf("list: %d %s", r.StatusCode, b)
	}
	// Revoke: the key stops working at once.
	if r, b := do(t, "DELETE", ts.URL+"/v1/keys/"+created.Info.ID, "", authed); r.StatusCode != 204 {
		t.Fatalf("revoke: want 204, got %d %s", r.StatusCode, b)
	}
	if r, _ := do(t, "POST", ts.URL+"/v1/chat/completions", `{"model":"a.gguf"}`, bearer(created.Key)); r.StatusCode != 401 {
		t.Fatalf("a revoked key: want 401, got %d", r.StatusCode)
	}
	if r, _ := do(t, "DELETE", ts.URL+"/v1/keys/"+created.Info.ID, "", authed); r.StatusCode != 404 {
		t.Fatalf("revoke twice: want 404, got %d", r.StatusCode)
	}
}

func TestCreateKeyValidatesInput(t *testing.T) {
	ts, _ := setupKeys(t)
	for _, body := range []string{
		`not json`, `{"name":"","scopes":["inference"]}`, `{"name":"x","scopes":[]}`,
		`{"name":"x","scopes":["admin"]}`, `{"name":"x","scopes":["inference"],"expires_at":"tomorrow"}`,
		`{"name":"x","scopes":["inference"],"expires_at":"2000-01-01T00:00:00Z"}`,
		`{"name":"x","scopes":["inference"],"extra":1}`,
	} {
		if r, b := do(t, "POST", ts.URL+"/v1/keys", body, authed); r.StatusCode != 400 {
			t.Errorf("%s: want 400, got %d %s", body, r.StatusCode, b)
		}
	}
}

// Without a key store, keys are never accepted and the key routes say so.
func TestNoKeyStore(t *testing.T) {
	ts, _ := setup(t, &fakeEngine{}, nil)
	if r, _ := do(t, "GET", ts.URL+"/v1/models", "", bearer("ntk_"+strings.Repeat("C", 43))); r.StatusCode != 401 {
		t.Errorf("a key without a store: want 401, got %d", r.StatusCode)
	}
	if r, _ := do(t, "GET", ts.URL+"/v1/keys", "", authed); r.StatusCode != 501 {
		t.Errorf("key routes without a store: want 501, got %d", r.StatusCode)
	}
}
