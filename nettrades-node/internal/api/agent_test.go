package api

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/agent"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/appkeys"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/policy"
)

const withTools = `{"model":"t.gguf","input":"hi","tools":[{"type":"mcp","server_label":"nettrades"}]}`

// #645: the same rules for the Launcher and for a program: a folder has to be
// chosen, the tools have to be allowed, and a program's key needs the scope.
func TestWhoMayUseTheTools(t *testing.T) {
	engineAsked := 0
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		engineAsked++
		item := `{"type":"function_call","call_id":"c1","name":"list_files","arguments":"{}"}`
		if b, _ := io.ReadAll(r.Body); strings.Contains(string(b), "function_call_output") {
			item = `{"type":"message","content":[{"type":"output_text","text":"One folder."}]}`
		}
		_, _ = io.WriteString(w, `data: {"type":"response.completed","response":{"status":"completed","output":[`+item+`]}}`+"\n\n")
	}))
	defer up.Close()
	db := openDB(t)
	keys, err := appkeys.Open(t.Context(), db, filepath.Join(t.TempDir(), "keys.json"))
	if err != nil {
		t.Fatal(err)
	}
	key := func(scopes ...string) (string, string) {
		k, info, err := keys.Create("p", scopes, nil)
		if err != nil {
			t.Fatal(err)
		}
		return k, info.ID
	}
	chatOnly, _ := key(appkeys.ScopeInference)
	agents, agentsID := key(appkeys.ScopeInference, appkeys.ScopeAgents)
	agentsOnly, _ := key(appkeys.ScopeAgents)
	settings, err := policy.Open(t.TempDir(), false) // Responses is off at first
	if err != nil {
		t.Fatal(err)
	}
	var forbidden error
	data := t.TempDir()
	runner := &agent.Runner{Record: agent.NewRecord(db, data), Allowed: func() error { return forbidden }}
	ts := httptest.NewServer(New(Deps{Token: tok, Engine: &fakeEngine{upstream: up.URL}, Downloads: &fakeDL{}, Keys: keys, Policy: settings,
		Agent: runner, GPUs: func(context.Context) gpu.Result { return gpu.Result{} }}))
	defer ts.Close()
	expect := func(what string, want int, method, path, body string, as map[string]string, has string) string {
		t.Helper()
		r, b := do(t, method, ts.URL+path, body, as)
		if r.StatusCode != want || !strings.Contains(string(b), has) {
			t.Errorf("%s: %d %s", what, r.StatusCode, b)
		}
		return string(b)
	}

	expect("no folder", 409, "POST", "/v1/responses", withTools, authed, "no folder is chosen")
	expect("a program chooses folders", 403, "PUT", "/v1/agent", `{"folders":[]}`, bearer(agents), "")
	expect("a program reads the state", 403, "GET", "/v1/agent", "", bearer(agents), "")
	expect("a program reads the record", 403, "GET", "/v1/agent/calls", "", bearer(agents), "")
	for _, bad := range []string{`{}`, `[]`, `{"folders":["x"],"more":1}`, `{"folders":["relative"]}`} {
		expect(bad, 400, "PUT", "/v1/agent", bad, authed, "")
	}
	own, _ := json.Marshal(data)
	expect("the NODE's own data", 400, "PUT", "/v1/agent", `{"folders":[`+string(own)+`]}`, authed, "its own data")
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "a.txt"), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	path, _ := json.Marshal(dir)
	expect("choosing", 200, "PUT", "/v1/agent", `{"folders":[`+string(path)+`]}`, authed, `"available":true`)

	// The Launcher's chat needs no format switched on; a program does.
	if out := expect("the Launcher", 200, "POST", "/v1/responses", withTools, authed, "One folder."); !strings.Contains(out, `"mcp_call"`) {
		t.Error(out)
	}
	expect("the Launcher without the tools", 404, "POST", "/v1/responses", `{"model":"t.gguf","input":"hi"}`, authed, "switched off")
	expect("a program, format off", 404, "POST", "/v1/responses", withTools, bearer(agents), "switched off")
	if err := settings.SetSettings(policy.Settings{Formats: &policy.Formats{Responses: true}}, time.Now()); err != nil {
		t.Fatal(err)
	}
	engineAsked = 0
	expect("a key for chat only", 403, "POST", "/v1/responses", withTools, bearer(chatOnly), "this application key")
	expect("a key without chat", 403, "POST", "/v1/responses", withTools, bearer(agentsOnly), "")
	expect("a model that can't", 400, "POST", "/v1/responses", strings.Replace(withTools, "t.gguf", "a.gguf", 1), authed, "can't use tools")
	expect("tools that aren't here", 400, "POST", "/v1/responses", strings.Replace(withTools, "nettrades", "other", 1), authed, "no tools with the server_label")
	if engineAsked != 0 {
		t.Errorf("the engine was asked %d times", engineAsked)
	}
	expect("a program", 200, "POST", "/v1/responses", withTools, bearer(agents), "One folder.")
	expect("the record", 200, "GET", "/v1/agent/calls", "", authed, `"caller":"`+agentsID+`"`)

	forbidden = errors.New("not on this computer")
	expect("not allowed", 403, "POST", "/v1/responses", withTools, authed, "not on this computer")
	expect("the state then", 200, "GET", "/v1/agent", "", authed, `"why":"not on this computer"`)
	expect("choosing then", 403, "PUT", "/v1/agent", `{"folders":[`+string(path)+`]}`, authed, "")
	expect("taking away then", 200, "PUT", "/v1/agent", `{"folders":[]}`, authed, `"folders":[]`)
}

func TestToolsWithoutADatabase(t *testing.T) {
	ts := setupPolicy(t, &fakeEngine{}, allFormats(t, false), nil)
	for _, c := range [][3]string{{"POST", "/v1/responses", withTools}, {"GET", "/v1/agent", ""}, {"PUT", "/v1/agent", `{"folders":[]}`}, {"GET", "/v1/agent/calls", ""},
		{"GET", "/v1/agent/questions", ""}, {"POST", "/v1/agent/questions/x", `{"allow":true}`},
		{"GET", "/v1/agent/servers", ""}, {"PUT", "/v1/agent/servers/x", `{}`}, {"DELETE", "/v1/agent/servers/x", ""}, {"POST", "/v1/agent/servers/x/check", ""}} {
		if r, b := do(t, c[0], ts.URL+c[1], c[2], authed); r.StatusCode != 503 {
			t.Errorf("%s %s: %d %s", c[0], c[1], r.StatusCode, b)
		}
	}
}

// #645: a change waits for the person, whoever asked for it. A program can
// neither see nor answer the questions, also not its own.
func TestAChangeAsksThePerson(t *testing.T) {
	dir := t.TempDir()
	arguments, _ := json.Marshal(`{"path":"` + filepath.Base(dir) + `/a.txt","content":"two"}`)
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		item := `{"type":"function_call","call_id":"c1","name":"write_file","arguments":` + string(arguments) + `}`
		if b, _ := io.ReadAll(r.Body); strings.Contains(string(b), "function_call_output") {
			item = `{"type":"message","content":[{"type":"output_text","text":"Finished."}]}`
		}
		_, _ = io.WriteString(w, `data: {"type":"response.completed","response":{"status":"completed","output":[`+item+`]}}`+"\n\n")
	}))
	defer up.Close()
	db := openDB(t)
	keys, err := appkeys.Open(t.Context(), db, filepath.Join(t.TempDir(), "keys.json"))
	if err != nil {
		t.Fatal(err)
	}
	key, info, err := keys.Create("My editor", []string{appkeys.ScopeInference, appkeys.ScopeAgents}, nil)
	if err != nil {
		t.Fatal(err)
	}
	var forbidden error
	runner := &agent.Runner{Record: agent.NewRecord(db, t.TempDir()), Allowed: func() error { return nil }, Changes: func() error { return forbidden }, Desk: agent.NewDesk(t.Context())}
	ts := httptest.NewServer(New(Deps{Token: tok, Engine: &fakeEngine{upstream: up.URL}, Downloads: &fakeDL{}, Keys: keys, Policy: allFormats(t, true),
		Agent: runner, GPUs: func(context.Context) gpu.Result { return gpu.Result{} }}))
	defer ts.Close()
	expect := func(what string, want int, method, path, body string, as map[string]string, has string) string {
		t.Helper()
		r, b := do(t, method, ts.URL+path, body, as)
		if r.StatusCode != want || !strings.Contains(string(b), has) {
			t.Errorf("%s: %d %s", what, r.StatusCode, b)
		}
		return string(b)
	}
	at, _ := json.Marshal(dir)
	folders := func(changes string) string { return `{"folders":[` + string(at) + `]` + changes + `}` }
	expect("choosing", 200, "PUT", "/v1/agent", folders(""), authed, `"changes":false`)
	forbidden = errors.New("not on this computer")
	expect("changes that aren't allowed", 403, "PUT", "/v1/agent", folders(`,"changes":[`+string(at)+`]`), authed, "not on this computer")
	expect("the state then", 200, "GET", "/v1/agent", "", authed, `"changes":{"available":false,"why":"not on this computer"}`)
	forbidden = nil
	expect("another folder", 400, "PUT", "/v1/agent", folders(`,"changes":["`+"elsewhere"+`"]`), authed, "isn't one of the chosen folders")
	expect("allowing changes", 200, "PUT", "/v1/agent", folders(`,"changes":[`+string(at)+`]`), authed, `"changes":true`)

	program := bearer(key)
	expect("a program reads the questions", 403, "GET", "/v1/agent/questions", "", program, "")
	expect("a program answers", 403, "POST", "/v1/agent/questions/x", `{"allow":true}`, program, "")
	for _, bad := range []string{``, `{}`, `{"allow":"yes"}`, `{"allow":true,"always":true}`} {
		expect(bad, 400, "POST", "/v1/agent/questions/x", bad, authed, "")
	}
	expect("a question that isn't there", 404, "POST", "/v1/agent/questions/x", `{"allow":true}`, authed, "isn't waiting any more")

	for _, c := range []struct {
		as            map[string]string
		who           string
		allow, status string
	}{
		{program, `"caller":"` + info.ID + `","program":"My editor"`, "false", "failed"},
		{authed, `"caller":"launcher","program":""`, "true", "completed"},
	} {
		var list struct {
			Version   uint64
			Questions []struct{ ID, Before, After string }
		}
		read := func(has string) {
			t.Helper()
			out := expect("the questions", 200, "GET", fmt.Sprintf("/v1/agent/questions?after=%d&wait=10", list.Version), "", authed, has)
			if err := json.Unmarshal([]byte(out), &list); err != nil {
				t.Fatal(err)
			}
		}
		read(`"questions":[]`)
		answer := make(chan string)
		go func() {
			_, b := do(t, "POST", ts.URL+"/v1/responses", withTools, c.as)
			answer <- string(b)
		}()
		read(c.who)
		if len(list.Questions) != 1 || list.Questions[0].After != "two" {
			t.Fatalf("%+v", list)
		}
		if _, err := os.Stat(filepath.Join(dir, "a.txt")); err == nil {
			t.Error("made before the answer")
		}
		q := "/v1/agent/questions/" + list.Questions[0].ID
		expect("the program answers its own question", 403, "POST", q, `{"allow":true}`, program, "")
		expect("the answer", 204, "POST", q, `{"allow":`+c.allow+`}`, authed, "")
		expect("the answer again", 404, "POST", q, `{"allow":true}`, authed, "")
		if out := <-answer; !strings.Contains(out, `"status":"`+c.status+`","type":"mcp_call"`) || !strings.Contains(out, "Finished.") {
			t.Errorf("%s: %s", c.who, out)
		}
		_, err := os.Stat(filepath.Join(dir, "a.txt"))
		if (err == nil) != (c.allow == "true") {
			t.Errorf("allowed %s: %v", c.allow, err)
		}
	}
}
