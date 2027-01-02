package api

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/preset"
)

// #296: the routes of saved instructions, and the copy that a conversation has.
func TestPresets(t *testing.T) {
	db := openDB(t)
	keys, err := appkeys.Open(t.Context(), db, "")
	if err != nil {
		t.Fatal(err)
	}
	appKey, _, err := keys.Create("editor", []string{appkeys.ScopeInference, appkeys.ScopeModelsRead}, nil)
	if err != nil {
		t.Fatal(err)
	}
	vault := history.New(db, func(func(string) bool, bool) (string, error) { return strings.Repeat("ab", 32), nil },
		func() history.Rules { return history.Rules{} })
	srv := httptest.NewServer(New(Deps{Token: tok, Keys: keys, Conversations: vault, Presets: preset.New(db, vault)}))
	defer srv.Close()
	without := httptest.NewServer(New(Deps{Token: tok}))
	defer without.Close()
	ask := func(url, credential, method, path, body string) (int, string) {
		t.Helper()
		req, err := http.NewRequest(method, url+path, strings.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Authorization", "Bearer "+credential)
		res, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer res.Body.Close()
		raw, _ := io.ReadAll(res.Body)
		return res.StatusCode, string(raw)
	}
	const id = "/00000000-0000-4000-8000-000000000001"
	longest, _ := json.Marshal(map[string]string{"name": "n", "text": strings.Repeat("\U0001F600", preset.MaxText)})
	for _, c := range []struct {
		method, path, body string
		want               int
	}{
		{"GET", "", "", 200},
		{"PUT", id, string(longest), 200},
		{"PUT", id, `{"name": "Short", "text": "One sentence."}`, 200},
		{"PUT", id, `{"name": "Short", "txt": "One sentence."}`, 400},
		{"PUT", id, `{"name": "", "text": "x"}`, 422},
		{"PUT", "/nonsense", `{"name": "a", "text": "x"}`, 422},
		{"PUT", id, `{"name": "a", "text": "` + strings.Repeat("x", maxPresetBody) + `"}`, 413},
		{"DELETE", "/00000000-0000-4000-8000-000000000002", "", 404},
	} {
		if got, body := ask(srv.URL, tok, c.method, "/v1/presets"+c.path, c.body); got != c.want {
			t.Errorf("%s %.60s %.60s: %d %.200s, want %d", c.method, c.path, c.body, got, body, c.want)
		}
		if got, _ := ask(srv.URL, appKey, c.method, "/v1/presets"+c.path, c.body); got != 403 {
			t.Errorf("%s %s with an application key: %d", c.method, c.path, got)
		}
		if got, _ := ask(without.URL, tok, c.method, "/v1/presets"+c.path, c.body); got != 503 {
			t.Errorf("%s %s without a database: %d", c.method, c.path, got)
		}
	}
	if _, body := ask(srv.URL, tok, "GET", "/v1/presets", ""); !strings.Contains(body, `"name":"Short","text":"One sentence."`) {
		t.Error(body)
	}
	// A conversation has its own copy, also when the saved ones are gone.
	const talk = "/v1/conversations/00000000-0000-4000-8000-000000000009"
	const first = `{"title": "a", "from": 0, "messages": [{"role": "user", "content": "x"}], "instructions": `
	if got, body := ask(srv.URL, tok, "PUT", talk, first+`{"name": "Short", "text": "One sentence."}}`); got != 200 {
		t.Fatal(got, body)
	}
	if got, body := ask(srv.URL, tok, "PUT", talk, first+`{"name": "Short", "text": ""}}`); got != 422 {
		t.Error(got, body)
	}
	if got, _ := ask(srv.URL, tok, "DELETE", "/v1/presets"+id, ""); got != 204 {
		t.Error(got)
	}
	if _, body := ask(srv.URL, tok, "GET", talk, ""); !strings.Contains(body, `"instructions":{"name":"Short","text":"One sentence."}`) {
		t.Error(body)
	}
}
