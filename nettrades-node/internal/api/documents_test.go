package api

import (
	"context"
	"encoding/json"
	"errors"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/agent"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/documents"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/embedder"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
)

func TestTheRoutesOfDocuments(t *testing.T) {
	db := openDB(t)
	keys, err := appkeys.Open(t.Context(), db, filepath.Join(t.TempDir(), "keys.json"))
	if err != nil {
		t.Fatal(err)
	}
	program, _, err := keys.Create("p", []string{appkeys.ScopeInference, appkeys.ScopeAgents}, nil)
	if err != nil {
		t.Fatal(err)
	}
	vault := history.New(db, func(func(string) bool, bool) (string, error) { return strings.Repeat("ab", 32), nil }, func() history.Rules { return history.Rules{} })
	var forbidden error
	runner := &agent.Runner{Record: agent.NewRecord(db, t.TempDir()), Allowed: func() error { return forbidden }, Documents: documents.New(db, vault)}
	ts := httptest.NewServer(New(Deps{Token: tok, Engine: &fakeEngine{}, Downloads: &fakeDL{}, Keys: keys, Policy: allFormats(t, true), Agent: runner,
		GPUs: func(context.Context) gpu.Result { return gpu.Result{} }}))
	defer ts.Close()
	expect := func(want int, method, path, body string, as map[string]string, has string) []byte {
		t.Helper()
		r, b := do(t, method, ts.URL+path, body, as)
		if r.StatusCode != want || !strings.Contains(string(b), has) {
			t.Errorf("%s %s: %d %s", method, path, r.StatusCode, b)
		}
		return []byte(b)
	}
	const text = "# Notice\nThe tenant can cancel three months before."
	var d documents.Document
	if err := json.Unmarshal(expect(201, "POST", "/v1/documents?name=my%20lease.md", text, authed, `"my lease.md"`), &d); err != nil {
		t.Fatal(err)
	}
	expect(200, "GET", "/v1/documents", "", authed, d.ID)
	expect(200, "GET", "/v1/documents/"+d.ID+"/passages/1", "", authed, "three months before")
	expect(200, "POST", "/v1/documents/search", `{"query":"cancel"}`, authed, "three months before")
	expect(404, "GET", "/v1/documents/"+d.ID+"/passages/2", "", authed, "")
	expect(404, "GET", "/v1/documents/"+d.ID+"/passages/x", "", authed, "")
	expect(422, "POST", "/v1/documents?name=a.exe", "x", authed, "only files that end in")
	expect(422, "POST", "/v1/documents", text, authed, "no name")
	expect(413, "POST", "/v1/documents?name=a.txt", strings.Repeat("a", documents.MaxFile+1), authed, "50 MB")
	// A file that goes with one question is read, and isn't kept.
	expect(200, "POST", "/v1/documents/read?name=my%20lease.md", text, authed, `{"parts":[{"heading":"Notice","text":"The tenant can cancel three months before."}]}`)
	expect(200, "POST", "/v1/documents/read?name=settings.toml", "a = 1", authed, `{"parts":[{"text":"a = 1"}]}`)
	expect(422, "POST", "/v1/documents/read?name=a.exe", "MZ\x00", authed, "only PDF, office documents and text files")
	expect(422, "POST", "/v1/documents/read?name=a.txt", " ", authed, "no text in it")
	expect(422, "POST", "/v1/documents/read", text, authed, "no name")
	expect(413, "POST", "/v1/documents/read?name=a.txt", strings.Repeat("a", documents.MaxFile+1), authed, "50 MB")
	if all, err := runner.Documents.List(t.Context()); err != nil || len(all) != 1 {
		t.Errorf("reading kept something: %v %v", all, err)
	}
	for _, bad := range []string{`{}`, `{"query":" "}`, `{"query":"x","limit":21}`, `{"query":"x","more":1}`} {
		expect(400, "POST", "/v1/documents/search", bad, authed, "")
	}
	// A program can't reach them, also not with the scope for agents.
	for _, c := range [][2]string{{"GET", ""}, {"POST", "?name=a.txt"}, {"DELETE", "/" + d.ID}, {"GET", "/" + d.ID + "/passages/1"}, {"POST", "/search"}, {"POST", "/read?name=a.txt"}} {
		expect(403, c[0], "/v1/documents"+c[1], "x", bearer(program), "")
	}
	// What isn't allowed any more can still be seen and removed.
	forbidden = errors.New("your organisation says no")
	expect(403, "POST", "/v1/documents?name=a.md", text, authed, "says no")
	expect(403, "POST", "/v1/documents/search", `{"query":"cancel"}`, authed, "says no")
	expect(403, "POST", "/v1/documents/read?name=a.md", text, authed, "says no")
	expect(403, "GET", "/v1/documents/"+d.ID+"/passages/1", "", authed, "says no")
	expect(403, "POST", "/v1/responses", strings.Replace(withTools, "nettrades", "documents", 1), authed, "says no")
	expect(200, "GET", "/v1/documents", "", authed, `"available":false`)
	expect(204, "DELETE", "/v1/documents/"+d.ID, "", authed, "")
	expect(404, "DELETE", "/v1/documents/"+d.ID, "", authed, "")

	none := setupPolicy(t, &fakeEngine{}, allFormats(t, true), nil)
	for _, c := range [][2]string{{"GET", "/v1/documents"}, {"POST", "/v1/documents?name=a.txt"}, {"POST", "/v1/documents/read?name=a.txt"}, {"DELETE", "/v1/documents/x"}} {
		if r, b := do(t, c[0], none.URL+c[1], "x", authed); r.StatusCode != 503 {
			t.Errorf("%v without a database: %d %s", c, r.StatusCode, b)
		}
	}
}

type aMeaning struct{ status embedder.Status }

func (m *aMeaning) Status() embedder.Status { return m.status }
func (m *aMeaning) Get(_ context.Context, site string) error {
	if site != "huggingface" {
		return embedder.ErrSite
	}
	m.status.State = embedder.StateDownloading
	return nil
}
func (m *aMeaning) Remove(context.Context) error {
	m.status.State = embedder.StateAbsent
	return nil
}

func TestTheModelThatFindsByMeaning(t *testing.T) {
	db := openDB(t)
	vault := history.New(db, func(func(string) bool, bool) (string, error) { return strings.Repeat("ab", 32), nil }, func() history.Rules { return history.Rules{} })
	var forbidden error
	runner := &agent.Runner{Record: agent.NewRecord(db, t.TempDir()), Allowed: func() error { return forbidden }, Documents: documents.New(db, vault)}
	d := Deps{Token: tok, Engine: &fakeEngine{}, Downloads: &fakeDL{}, Policy: allFormats(t, true), Agent: runner, BaseCtx: t.Context(),
		Meaning: &aMeaning{embedder.Status{State: embedder.StateAbsent, Bytes: embedder.FileBytes}},
		GPUs:    func(context.Context) gpu.Result { return gpu.Result{} }}
	ts := httptest.NewServer(New(d))
	defer ts.Close()
	expect := func(url string, want int, method, path, body, has string) {
		t.Helper()
		if r, b := do(t, method, url+path, body, authed); r.StatusCode != want || !strings.Contains(string(b), has) {
			t.Errorf("%s %s %s: %d %s", method, path, body, r.StatusCode, b)
		}
	}
	const meaning = "/v1/documents/meaning"
	expect(ts.URL, 201, "POST", "/v1/documents?name=a.txt", "One.", "")
	expect(ts.URL, 200, "GET", "/v1/documents", "", `"meaning":{"state":"absent","bytes":309855456,"waiting_passages":1}`)
	expect(ts.URL, 200, "POST", "/v1/documents/search", `{"query":"one"}`, `"by_meaning":false`)
	for _, bad := range []string{``, `{}`, `{"site":"https://example.org"}`, `{"site":"huggingface","url":"x"}`} {
		expect(ts.URL, 400, "POST", meaning, bad, "")
	}
	expect(ts.URL, 200, "POST", meaning, `{"site":"huggingface"}`, `"state":"downloading"`)
	forbidden = errors.New("your organisation says no")
	expect(ts.URL, 403, "POST", meaning, `{"site":"huggingface"}`, "says no")
	expect(ts.URL, 200, "DELETE", meaning, "", `"state":"absent"`)
	forbidden = nil

	d.Meaning = nil
	none := httptest.NewServer(New(d))
	defer none.Close()
	expect(none.URL, 200, "GET", "/v1/documents", "", `"meaning":null`)
	expect(none.URL, 501, "POST", meaning, `{"site":"huggingface"}`, "")
}
