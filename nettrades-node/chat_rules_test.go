package main

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// #644, through the whole program: a computer with a chat joins an
// organisation. The chat stays the person's own. For chats that begin
// afterwards the organisation's rule counts, also after a restart while the
// Coordinator can't be reached.
func TestTheRuleForChatsOfAnOrganisation(t *testing.T) {
	dir := t.TempDir()
	const mine, theirs = "/v1/conversations/00000000-0000-4000-8000-000000000001", "/v1/conversations/00000000-0000-4000-8000-000000000002"
	const words = `{"title": "Mars", "from": 0, "messages": [{"role": "user", "content": "How long is a day?"}]}`
	const all = "/v1/conversations"

	ask, stop := runningDaemon(t, dir, &lateLog{})
	if code, out := ask("PUT", mine, words); code != 200 || !strings.Contains(out, `"own":true`) {
		t.Fatal(code, out)
	}
	if code, out := ask("PUT", "/v1/policy", `{"chat_delete_days": 30}`); code != 200 || !strings.Contains(out, `"delete_days":30`) {
		t.Fatal(code, out)
	}
	stop()

	coordinator := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/nodes/enrol" {
			w.WriteHeader(201)
			io.WriteString(w, `{"node_key":"nd-00000000000000aa","endpoint":"127.0.0.1","audience":"nettrades-coordinator","heartbeat_token_seconds":60}`)
			return
		}
		io.WriteString(w, `{"status":"ok","policy":{"operational_mode":"sovereign","chats":{"keep_days":365,"delete_days":0,"people_delete":"list","unrecorded":false,"hold":false}}}`)
	}))
	defer coordinator.Close()
	if _, err := enrol(context.Background(), enrolOptions{Coordinator: coordinator.URL, TokenFile: "-", DataDir: dir, Hostname: "h"}, strings.NewReader("tok")); err != nil {
		t.Fatal(err)
	}
	ask, stop = runningDaemon(t, dir, &lateLog{})
	type inForce struct {
		Chats struct {
			SetByOrganisation bool `json:"set_by_organisation"`
			Unsaved           bool `json:"unsaved_allowed"`
		}
		Organisation struct {
			Chats struct {
				KeepDays int `json:"keep_days"`
			}
		}
	}
	rule := func() (p inForce) {
		t.Helper()
		_, out := ask("GET", "/v1/policy", "")
		if err := json.Unmarshal([]byte(out), &p); err != nil {
			t.Fatal(err, out)
		}
		return p
	}
	for deadline := time.Now().Add(10 * time.Second); rule().Organisation.Chats.KeepDays != 365; time.Sleep(10 * time.Millisecond) {
		if time.Now().After(deadline) {
			t.Fatalf("the rule never came: %+v", rule())
		}
	}
	if p := rule(); !p.Chats.SetByOrganisation || p.Chats.Unsaved {
		t.Errorf("in force: %+v", p)
	}
	if code, out := ask("PUT", "/v1/policy", `{"chat_delete_days": 1}`); code != 409 {
		t.Errorf("a time of the person's own: %d %s, want 409", code, out)
	}
	if code, out := ask("PUT", theirs, words); code != 200 || !strings.Contains(out, `"own":false`) || !strings.Contains(out, `"delete":"kept"`) {
		t.Fatal(code, out)
	}
	stop()

	coordinator.Close()
	ask, _ = runningDaemon(t, dir, &lateLog{})
	if code, out := ask("DELETE", theirs, ""); code != 200 || !strings.Contains(out, `"kept":true`) {
		t.Errorf("a chat of the organisation: %d %s", code, out)
	}
	if code, _ := ask("DELETE", mine, ""); code != 204 {
		t.Errorf("the person's own chat: %d, want 204", code)
	}
	if code, out := ask("GET", all, ""); code != 200 || strings.Contains(out, "Mars") {
		t.Errorf("the list: %d %s", code, out)
	}
}
