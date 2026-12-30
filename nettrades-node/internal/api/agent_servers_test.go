package api

import (
	"context"
	"encoding/json"
	"errors"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/agent"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/history"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/secrets"
)

// #646: only the Launcher adds, approves and changes programs, and nothing
// gives the value of a setting. internal/agent tests what they may do.
func TestTheRoutesOfPrograms(t *testing.T) {
	db := openDB(t)
	places := []secrets.Store{secrets.FileStore{Path: filepath.Join(t.TempDir(), "data-key")}}
	vault := history.New(db, func(fits func(string) bool, create bool) (string, error) {
		return secrets.DataKey(places, fits, create)
	}, func() history.Rules { return history.Rules{} })
	keys, err := appkeys.Open(t.Context(), db, filepath.Join(t.TempDir(), "keys.json"))
	if err != nil {
		t.Fatal(err)
	}
	key, _, err := keys.Create("p", []string{appkeys.ScopeInference, appkeys.ScopeAgents}, nil)
	if err != nil {
		t.Fatal(err)
	}
	var forbidden error
	runner := &agent.Runner{Record: agent.NewRecord(db, t.TempDir()), Allowed: func() error { return nil },
		Servers: &agent.Servers{DB: db, Vault: vault, Dir: t.TempDir(), Allowed: func(string, []string) error { return forbidden }}}
	ts := httptest.NewServer(New(Deps{Token: tok, Engine: &fakeEngine{}, Downloads: &fakeDL{}, Keys: keys, Policy: allFormats(t, true), Agent: runner,
		GPUs: func(context.Context) gpu.Result { return gpu.Result{} }}))
	defer ts.Close()
	expect := func(what string, want int, method, path, body string, as map[string]string, has string) string {
		t.Helper()
		r, b := do(t, method, ts.URL+"/v1/agent/servers"+path, body, as)
		if r.StatusCode != want || !strings.Contains(string(b), has) || strings.Contains(string(b), "hush-hush") {
			t.Errorf("%s: %d %s", what, r.StatusCode, b)
		}
		return string(b)
	}
	program, _ := json.Marshal(os.Args[0])
	add := `{"command":` + string(program) + `,"args":["x"],"settings":{"TOKEN":"hush-hush"}}`
	routes := [][3]string{{"GET", "", ""}, {"PUT", "/notes", add}, {"POST", "/notes/check", ""}, {"POST", "/notes/approve", `{"digest":"x"}`}, {"PUT", "/notes/use", `{"on":true}`}, {"DELETE", "/notes", ""}}
	for _, r := range routes {
		expect("a program "+r[0]+r[1], 403, r[0], r[1], r[2], bearer(key), "")
	}
	for _, r := range routes[2:] {
		expect("none there "+r[0]+r[1], 404, r[0], r[1], r[2], authed, "there is no program")
	}
	expect("none", 200, "GET", "", "", authed, `{"servers":[]}`)
	for _, bad := range []string{``, `[]`, `{"command":"nt-there-is-none"}`, `{"command":` + string(program) + `,"more":1}`} {
		expect(bad, 400, "PUT", "/notes", bad, authed, "")
	}
	expect("a name", 400, "PUT", "/Notes", add, authed, "small letters")
	expect("adding", 200, "PUT", "/notes", add, authed, `"state":"program"`)
	expect("the settings", 200, "GET", "", "", authed, `"settings":["TOKEN"]`)
	expect("something else than was shown", 409, "POST", "/notes/approve", `{"digest":"x"}`, authed, "look at it again")
	expect("a tool that isn't approved", 400, "PUT", "/notes/use", `{"tools":{"add":"ask"}}`, authed, "no approved tool")
	expect("off", 200, "PUT", "/notes/use", `{"on":false}`, authed, `"on":false`)
	question := `{"model":"t.gguf","input":"hi","tools":[{"type":"mcp","server_label":"notes"}]}`
	if r, b := do(t, "POST", ts.URL+"/v1/responses", question, authed); r.StatusCode != 400 || !strings.Contains(string(b), "no tools with the server_label") {
		t.Errorf("one that is off: %d %s", r.StatusCode, b)
	}
	forbidden = errors.New("your organisation hasn't allowed this program")
	expect("the state then", 200, "GET", "", "", authed, `"state":"forbidden"`)
	expect("adding then", 400, "PUT", "/other", add, authed, "hasn't allowed")
	expect("removing then", 204, "DELETE", "/notes", "", authed, "")
}
