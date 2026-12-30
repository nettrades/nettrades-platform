package main

import (
	"encoding/json"
	"strings"
	"testing"
	"time"
)

// #173: during a pause the model's memory is free, other programs are refused
// with the time to come back, and the person's own question is answered.
func TestAPauseOfTheNode(t *testing.T) {
	dir := t.TempDir()
	putModels(t, dir+"/models", map[string]string{"m.gguf": "x"})
	ask, _ := runningDaemon(t, dir, &lateLog{}, func(*options) {})
	chat := func(as ...string) (int, string) {
		return ask("POST", "/v1/chat/completions", `{"model":"m.gguf"}`, as...)
	}
	if code, out := chat(); code != 200 {
		t.Fatalf("a chat: %d %s", code, out)
	}
	_, made := ask("POST", "/v1/keys", `{"name":"editor","scopes":["inference"]}`)
	var key struct {
		Key string `json:"key"`
	}
	if err := json.Unmarshal([]byte(made), &key); err != nil || key.Key == "" {
		t.Fatalf("a key: %s", made)
	}
	if code, out := chat(key.Key); code != 200 {
		t.Fatalf("a program: %d %s", code, out)
	}
	end := time.Now().Add(time.Hour).Format(time.RFC3339)
	if code, out := ask("PUT", "/v1/policy", `{"paused_until":"`+end+`"}`); code != 200 || !strings.Contains(out, end) {
		t.Fatalf("pause: %d %s", code, out)
	}
	if code, out := chat(key.Key); code != 503 || !strings.Contains(out, "is paused on this computer until ") {
		t.Errorf("a program during the pause: %d %s", code, out)
	}
	for deadline := time.Now().Add(20 * time.Second); ; time.Sleep(100 * time.Millisecond) {
		if _, out := ask("GET", "/health", ""); strings.Contains(out, `"model_stopped":"paused"`) && strings.Contains(out, `"paused_until":"`+end) {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("the model was never stopped")
		}
	}
	if code, out := chat(); code != 200 {
		t.Errorf("the person during the pause: %d %s", code, out)
	}
	if code, out := ask("PUT", "/v1/policy", `{"paused_until":null}`); code != 200 || !strings.Contains(out, `"paused_until":""`) {
		t.Errorf("the end: %d %s", code, out)
	}
	if code, out := chat(key.Key); code != 200 {
		t.Errorf("a program after it: %d %s", code, out)
	}
}
