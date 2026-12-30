package main

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// #645: the assistant's tools in the whole daemon. They are off until the
// person has chosen a folder. In an organisation they are off until it allows
// them, and what the person chose before doesn't count until then.
func TestTheAssistantsToolsInTheDaemon(t *testing.T) {
	isRoot = func() bool { return false }
	dir, work := t.TempDir(), t.TempDir()
	putModels(t, filepath.Join(dir, "models"), map[string]string{"m.gguf": "x"})
	folder, _ := json.Marshal(work)
	own, _ := json.Marshal(filepath.Join(dir, "models"))
	const question = `{"model":"m.gguf","input":"hi","tools":[{"type":"mcp","server_label":"nettrades"}]}`

	ask, stop := runningDaemon(t, dir, &lateLog{})
	if code, out := ask("GET", "/v1/agent", ""); code != 200 || !strings.Contains(out, `"available":true`) || !strings.Contains(out, `"folders":[]`) {
		t.Fatalf("at first: %d %s", code, out)
	}
	if code, out := ask("POST", "/v1/responses", question); code != 409 {
		t.Errorf("without a folder: %d %s", code, out)
	}
	if code, out := ask("PUT", "/v1/agent", `{"folders":[`+string(own)+`]}`); code != 400 {
		t.Errorf("the NODE's own data: %d %s", code, out)
	}
	if code, out := ask("PUT", "/v1/agent", `{"folders":[`+string(folder)+`]}`); code != 200 {
		t.Fatalf("choosing: %d %s", code, out)
	}
	// The file of this model says nothing about tools.
	if code, out := ask("POST", "/v1/responses", question); code != 400 || !strings.Contains(out, "can't use tools") {
		t.Errorf("with a folder: %d %s", code, out)
	}
	// Alone, a person may add any program with tools (#646).
	self, _ := json.Marshal(os.Args[0])
	program := `{"command":` + string(self) + `,"args":["a"]}`
	if code, out := ask("PUT", "/v1/agent/servers/notes", program); code != 200 || !strings.Contains(out, `"state":"program"`) {
		t.Errorf("a program: %d %s", code, out)
	}
	stop()

	allows := `,"agent_tools":true`
	coordinator := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/nodes/enrol" {
			w.WriteHeader(201)
			_, _ = io.WriteString(w, `{"node_key":"nd-00000000000000aa","endpoint":"127.0.0.1","audience":"nettrades-coordinator","heartbeat_token_seconds":60}`)
			return
		}
		_, _ = io.WriteString(w, `{"status":"ok","policy":{"operational_mode":"hybrid","model_source":"catalogue"`+allows+`}}`)
	}))
	defer coordinator.Close()
	if _, err := enrol(context.Background(), enrolOptions{Coordinator: coordinator.URL, TokenFile: "-", DataDir: dir, Hostname: "h"}, strings.NewReader("tok")); err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct {
		allows    string
		code      int
		available string
		changes   string
		program   string
	}{
		{allows, 400, `"available":true`, `"changes":{"available":false`, "forbidden"},
		{allows + `,"agent_servers":[` + program + `]`, 400, `"available":true`, `"changes":{"available":false`, "program"},
		{allows + `,"agent_changes":true`, 400, `"available":true`, `"changes":{"available":true`, "forbidden"},
		{`,"agent_changes":true`, 403, `"available":false`, `"changes":{"available":false`, "forbidden"},
		{"", 403, `"available":false`, `"changes":{"available":false`, "forbidden"},
	} {
		allows = c.allows
		ask, stop = runningDaemon(t, dir, &lateLog{})
		for deadline := time.Now().Add(10 * time.Second); ; time.Sleep(10 * time.Millisecond) {
			_, rules := ask("GET", "/v1/policy", "")
			_, servers := ask("GET", "/v1/agent/servers", "")
			if _, out := ask("GET", "/v1/agent", ""); strings.Contains(rules, `"hybrid"`) && strings.Contains(out, c.available) && strings.Contains(out, c.changes) && strings.Contains(servers, `"state":"`+c.program+`"`) {
				break
			}
			if time.Now().After(deadline) {
				t.Fatalf("allowed %q: the rule never counted", c.allows)
			}
		}
		if code, out := ask("POST", "/v1/responses", question); code != c.code {
			t.Errorf("allowed %q: %d %s", c.allows, code, out)
		}
		stop()
	}
}

// A person's home that isn't there would keep every program from starting.
func TestWhereProgramsAreStarted(t *testing.T) {
	home := t.TempDir()
	for _, name := range []string{"HOME", "USERPROFILE"} {
		t.Setenv(name, home)
	}
	if got := startIn("data"); got != home {
		t.Errorf("a home: %q", got)
	}
	for _, name := range []string{"HOME", "USERPROFILE"} {
		t.Setenv(name, filepath.Join(home, "none"))
	}
	if got := startIn("data"); got != "data" {
		t.Errorf("none: %q", got)
	}
}
