package api

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

func openDB(t *testing.T) *store.DB {
	t.Helper()
	db, err := store.Open(t.Context(), filepath.Join(t.TempDir(), "node.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	return db
}

func TestConversations(t *testing.T) {
	db := openDB(t)
	keys, err := appkeys.Open(t.Context(), db, "")
	if err != nil {
		t.Fatal(err)
	}
	appKey, _, err := keys.Create("editor", []string{appkeys.ScopeInference, appkeys.ScopeModelsRead}, nil)
	if err != nil {
		t.Fatal(err)
	}
	var rules history.Rules
	saved := history.New(db, func(func(string) bool, bool) (string, error) { return strings.Repeat("ab", 32), nil },
		func() history.Rules { return rules })
	srv := httptest.NewServer(New(Deps{Token: tok, Keys: keys, Conversations: saved}))
	defer srv.Close()
	without := httptest.NewServer(New(Deps{Token: tok}))
	defer without.Close()

	ask := func(url, credential, method, path, body string) (int, map[string]any) {
		t.Helper()
		req, err := http.NewRequest(method, url+"/v1/conversations"+path, strings.NewReader(body))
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
		out := map[string]any{}
		_ = json.Unmarshal(raw, &out)
		return res.StatusCode, out
	}
	const one, two = "/00000000-0000-4000-8000-000000000001", "/00000000-0000-4000-8000-000000000002"
	const first = `{"title": "Mars", "from": 0, "messages": [{"role": "user", "content": "How long is a day?"}]}`
	const answer = `{"from": 1, "messages": [{"role": "assistant", "content": "24 h 37 min", "model": "Small One"}]}`

	for _, c := range []struct {
		method, path, body string
		want               int
	}{
		{"PUT", one, first, 200},
		{"PUT", one, answer, 200},
		{"PUT", one, answer, 200}, // the same again
		{"PUT", one, `{"from": 5, "messages": [{"role": "user", "content": "x"}]}`, 409},
		{"PUT", two, answer, 404},
		{"PUT", two, first, 200},
		{"PUT", "/nonsense", first, 422},
		{"PUT", two, `{"from": 0, "message": []}`, 400},
		{"PUT", two, `{"title": "` + strings.Repeat("x", maxConversationBody) + `"}`, 413},
		{"GET", "?limit=0", "", 422},
		{"GET", "?before=yesterday", "", 422},
		{"GET", "/00000000-0000-4000-8000-000000000003", "", 404},
	} {
		if got, out := ask(srv.URL, tok, c.method, c.path, c.body); got != c.want {
			t.Errorf("%s %s = %d %v, want %d", c.method, c.path, got, out, c.want)
		}
		// Nobody else gets in, and without a database it is said so.
		if got, _ := ask(srv.URL, appKey, c.method, c.path, c.body); got != 403 {
			t.Errorf("with an application key: %s %s = %d, want 403", c.method, c.path, got)
		}
		if got, _ := ask(without.URL, tok, c.method, c.path, c.body); got != 503 {
			t.Errorf("without a database: %s %s = %d, want 503", c.method, c.path, got)
		}
	}

	_, out := ask(srv.URL, tok, "GET", one, "")
	if m := out["messages"].([]any); len(m) != 2 || m[1].(map[string]any)["model"] != "Small One" {
		t.Errorf("the conversation: %v", out)
	}
	_, out = ask(srv.URL, tok, "GET", "?limit=1", "")
	page := out["conversations"].([]any)
	last := page[0].(map[string]any)
	if len(page) != 1 || "/"+last["id"].(string) != two {
		t.Fatalf("the first page: %v", out)
	}
	_, out = ask(srv.URL, tok, "GET", "?before="+last["changed_at"].(string)+"&id="+last["id"].(string), "")
	if page := out["conversations"].([]any); len(page) != 1 || page[0].(map[string]any)["title"] != "Mars" {
		t.Errorf("the second page: %v", out)
	}

	for _, path := range []string{one, ""} {
		if got, _ := ask(srv.URL, appKey, "DELETE", path, ""); got != 403 {
			t.Errorf("with an application key: DELETE %s = %d, want 403", path, got)
		}
	}
	// In an organisation its rule decides (#644).
	rules = history.Rules{Organisation: "ca-x", Rule: policy.ChatRule{PeopleDelete: "no"}}
	const theirs = "/00000000-0000-4000-8000-00000000000f"
	if got, out := ask(srv.URL, tok, "PUT", theirs, `{"title":"T","from":0,"messages":[{"role":"user","content":"x"}]}`); got != 200 || out["conversation"].(map[string]any)["delete"] != "no" {
		t.Errorf("PUT = %d %v", got, out)
	}
	if got, out := ask(srv.URL, tok, "DELETE", theirs, ""); got != 403 {
		t.Errorf("DELETE of what the organisation keeps = %d %v", got, out)
	}
	rules.Rule.PeopleDelete = "list"
	if got, out := ask(srv.URL, tok, "DELETE", theirs, ""); got != 200 || out["kept"] != true {
		t.Errorf("DELETE from the list = %d %v", got, out)
	}
	rules = history.Rules{}

	if got, _ := ask(srv.URL, tok, "DELETE", one, ""); got != 204 {
		t.Errorf("DELETE = %d", got)
	}
	if got, _ := ask(srv.URL, tok, "PUT", one, answer); got != 404 {
		t.Errorf("a late answer = %d, want 404", got)
	}
	if got, out := ask(srv.URL, tok, "DELETE", "", ""); got != 200 || out["deleted"] != 1.0 {
		t.Errorf("DELETE all = %d %v", got, out)
	}
}
