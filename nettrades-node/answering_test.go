package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/presence"
)

// #611: the whole daemon of an enrolled NODE answers a question of somebody
// else, with the model that its person has loaded.
func TestTheDaemonAnswersForTheOrganisation(t *testing.T) {
	dir := t.TempDir()
	putModels(t, filepath.Join(dir, "models"), map[string]string{"good.gguf": "good"})
	questions, answers := make(chan string, 1), make(chan []byte, 1)
	coordinator := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		switch r.URL.Path {
		case "/nodes/enrol":
			w.WriteHeader(201)
			_, _ = io.WriteString(w, `{"node_key":"nd-00000000000000aa","endpoint":"127.0.0.1","audience":"nettrades-coordinator","heartbeat_token_seconds":60}`)
		case "/nodes/heartbeat":
			_, _ = io.WriteString(w, `{"status":"ok","policy":{"operational_mode":"sovereign","answers":true}}`)
		case "/nodes/work":
			if want := `{"sha256":"` + sumOf("good") + `"}`; string(body) != want {
				t.Errorf("offered %s", body)
			}
			select {
			case q := <-questions:
				_, _ = io.WriteString(w, `{"job":"j1","request":`+q+`}`)
			case <-r.Context().Done():
			case <-time.After(5 * time.Second):
				w.WriteHeader(204)
			}
		case "/nodes/work/answer":
			answers <- body
			w.WriteHeader(204)
		}
	}))
	defer coordinator.Close()
	if _, err := enrol(context.Background(), enrolOptions{Coordinator: coordinator.URL, TokenFile: "-", DataDir: dir, Hostname: "h"}, strings.NewReader("tok")); err != nil {
		t.Fatal(err)
	}
	var mu sync.Mutex
	var log strings.Builder
	ask, stop := runningDaemon(t, dir, &lateLog{}, func(o *options) {
		o.Logf = func(format string, args ...any) {
			mu.Lock()
			defer mu.Unlock()
			fmt.Fprintf(&log, format+"\n", args...)
		}
	})
	state := func(want string) {
		t.Helper()
		for deadline := time.Now().Add(20 * time.Second); ; time.Sleep(20 * time.Millisecond) {
			_, out := ask("GET", "/health", "")
			if strings.Contains(out, `"answers_others":{"state":"`+want+`"`) {
				return
			}
			if time.Now().After(deadline) {
				t.Fatalf("not %s: %s", want, out)
			}
		}
	}
	state("no_model")
	if code, out := ask("POST", "/v1/chat/completions", `{"model":"good.gguf"}`); code != 200 {
		t.Fatalf("%d %s", code, out)
	}
	state("waiting")
	questions <- `{"model":"Office","messages":[{"role":"user","content":"a secret question"}]}`
	got := <-answers
	if !bytes.Contains(got, []byte(`{"status":200,`)) || !bytes.Contains(got, []byte("good.gguf")) || !bytes.HasSuffix(got, []byte("E\x00\x00\x00\x00")) {
		t.Errorf("%q", got)
	}
	state("waiting")
	if _, out := ask("GET", "/health", ""); !strings.Contains(out, `"answered":1`) {
		t.Error(out)
	}
	if code, out := ask("PUT", "/v1/policy", `{"answer_others": false}`); code != 200 {
		t.Fatalf("%d %s", code, out)
	}
	state("refused")
	if code, out := ask("PUT", "/v1/policy", `{"answer_others": null, "paused_until": "resumed"}`); code != 200 {
		t.Fatalf("%d %s", code, out)
	}
	state("busy")
	stop()
	mu.Lock()
	defer mu.Unlock()
	if log.Len() == 0 || strings.Contains(log.String(), "secret question") {
		t.Errorf("no log, or a question in it: %s", log.String())
	}
}

// #939: a computer with nobody at it gets the model that the administrator named
// from the Coordinator, loads it, and waits for questions.
func TestTheDaemonKeepsAModelReady(t *testing.T) {
	dir, sum := t.TempDir(), sumOf("good")
	offered, said := make(chan string, 100), make(chan string, 100)
	coordinator := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		switch r.URL.Path {
		case "/nodes/enrol":
			w.WriteHeader(201)
			_, _ = io.WriteString(w, `{"node_key":"nd-00000000000000aa","endpoint":"127.0.0.1","audience":"nettrades-coordinator","heartbeat_token_seconds":60}`)
		case "/nodes/heartbeat":
			_, _ = io.WriteString(w, `{"status":"ok","policy":{"operational_mode":"sovereign","answers":true,"keeps_model":"`+sum+`"}}`)
			said <- string(body)
		case "/nodes/models":
			_, _ = io.WriteString(w, `{"models":[{"sha256":"`+sum+`","filename":"good.gguf","name":"Good","size_bytes":4}]}`)
		case "/nodes/models/file":
			_, _ = io.WriteString(w, "good")
		case "/nodes/work":
			offered <- string(body)
			select {
			case <-r.Context().Done():
			case <-time.After(5 * time.Second):
				w.WriteHeader(204)
			}
		}
	}))
	defer coordinator.Close()
	if _, err := enrol(context.Background(), enrolOptions{Coordinator: coordinator.URL, TokenFile: "-", DataDir: dir, Hostname: "h"}, strings.NewReader("tok")); err != nil {
		t.Fatal(err)
	}
	ask, stop := runningDaemon(t, dir, &lateLog{}, func(o *options) { o.Logf = t.Logf })
	defer stop()
	for which, from := range map[string]chan string{sum: offered, `"standby":"ready"`: said} {
		for late := time.After(30 * time.Second); ; {
			select {
			case got := <-from:
				if strings.Contains(got, which) {
					break
				}
				continue
			case <-late:
				_, health := ask("GET", "/health", "")
				t.Fatalf("never %s: %s", which, health)
			}
			break
		}
	}
	if _, health := ask("GET", "/health", ""); !strings.Contains(health, `"keeps_ready":"ready"`) {
		t.Error(health)
	}
}

// #944: a computer with a graphics card and nobody at it answers two people at
// the same time: the engine here answers neither before both are there. With
// somebody at the computer only one question is taken at a time.
func TestTheDaemonAnswersSeveralAtOnce(t *testing.T) {
	dir := t.TempDir()
	putModels(t, filepath.Join(dir, "models"), map[string]string{"good.gguf": "good"})
	questions, answers := make(chan string, 2), make(chan []byte, 2)
	var busiest atomic.Int64 // the most answers that it said it was writing
	coordinator := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		switch r.URL.Path {
		case "/nodes/enrol":
			w.WriteHeader(201)
			_, _ = io.WriteString(w, `{"node_key":"nd-00000000000000aa","endpoint":"127.0.0.1","audience":"nettrades-coordinator","heartbeat_token_seconds":60}`)
		case "/nodes/heartbeat":
			_, _ = io.WriteString(w, `{"status":"ok","policy":{"operational_mode":"sovereign","answers":true}}`)
		case "/nodes/work":
			n, _ := strconv.ParseInt(r.Header.Get("X-NETTRADES-Busy"), 10, 64)
			busiest.Store(max(busiest.Load(), n))
			select {
			case q := <-questions:
				_, _ = io.WriteString(w, `{"job":"`+rand.Text()+`","request":`+q+`}`)
			case <-r.Context().Done():
			case <-time.After(5 * time.Second):
				w.WriteHeader(204)
			}
		case "/nodes/work/answer":
			answers <- body
			w.WriteHeader(204)
		}
	}))
	defer coordinator.Close()
	if _, err := enrol(context.Background(), enrolOptions{Coordinator: coordinator.URL, TokenFile: "-", DataDir: dir, Hostname: "h"}, strings.NewReader("tok")); err != nil {
		t.Fatal(err)
	}
	var here atomic.Bool
	ask, _ := runningDaemon(t, dir, &lateLog{}, func(o *options) {
		o.Logf = t.Logf
		o.presence = func(context.Context) (presence.State, error) {
			return presence.State{Somebody: here.Load()}, nil
		}
	})
	// Until the Coordinator's rules are there, no model of one's own is allowed.
	for deadline := time.Now().Add(20 * time.Second); ; time.Sleep(20 * time.Millisecond) {
		code, out := ask("POST", "/v1/chat/completions", `{"model":"good.gguf"}`)
		if code == 200 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("%d %s", code, out)
		}
	}
	two := func(word string) {
		t.Helper()
		for range 2 {
			questions <- `{"model":"Office","messages":[{"role":"user","content":"` + word + `"}]}`
		}
		for range 2 {
			select {
			case got := <-answers:
				if !bytes.Contains(got, []byte(`{"status":200,`)) || !bytes.Contains(got, []byte("good.gguf")) {
					t.Errorf("%s: %q", word, got)
				}
			case <-time.After(30 * time.Second):
				t.Fatalf("%s: no answer", word)
			}
		}
	}
	two("together")
	// One more place may ask while both are being written.
	if n := busiest.Load(); n < 1 || n > 2 {
		t.Errorf("it asked for a question beside %d others", busiest.Load())
	}
	// Somebody sits down. What was seen before counts for two seconds.
	here.Store(true)
	time.Sleep(3 * time.Second)
	busiest.Store(0)
	two("one by one")
	if busiest.Load() != 0 {
		t.Error("with somebody at the computer it asked for a second question")
	}
}
