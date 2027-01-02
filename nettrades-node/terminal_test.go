package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
)

const small = "Qwen3.5-0.8B-Q4_K_M.gguf"

// nodeStub answers like the daemon. Its fields are what a test changes.
type nodeStub struct {
	*httptest.Server
	have    string // what GET /v1/models lists
	loaded  string
	stream  string // the answer to a chat
	refuse  string // why a download is refused
	notUsed string // what /health says of a graphics card that can't be used
	asked   map[string]any
	wanted  models.Request
	states  []models.Job // what GET /v1/models/download/{id} answers, in order
	polls   atomic.Int32
	paused  atomic.Bool
	running []models.Job
}

func stub(t *testing.T) *nodeStub {
	s := &nodeStub{}
	mux := http.NewServeMux()
	reply := func(w http.ResponseWriter, v any) { _ = json.NewEncoder(w).Encode(v) }
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, _ *http.Request) {
		reply(w, map[string]any{"status": "ok", "version": "1.2.3", "model": s.loaded, "card_not_used": s.notUsed})
	})
	mux.HandleFunc("GET /v1/gpus", func(w http.ResponseWriter, _ *http.Request) {
		fmt.Fprint(w, `{"gpus":[{"vendor":"nvidia","index":0,"name":"A card","vram_total_mib":8192,"vram_free_mib":8192}]}`)
	})
	mux.HandleFunc("GET /v1/models", func(w http.ResponseWriter, _ *http.Request) {
		fmt.Fprintf(w, `{"data":[%s]}`, s.have)
	})
	mux.HandleFunc("GET /v1/models/download", func(w http.ResponseWriter, _ *http.Request) {
		reply(w, map[string]any{"downloads": s.running, "free_bytes": int64(500 * gigabyte)})
	})
	mux.HandleFunc("POST /v1/models/download", func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewDecoder(r.Body).Decode(&s.wanted)
		if s.refuse != "" {
			w.WriteHeader(http.StatusForbidden)
			reply(w, map[string]string{"error": s.refuse})
			return
		}
		w.WriteHeader(http.StatusAccepted)
		reply(w, models.Job{ID: "j1", State: models.StateRunning, Total: -1})
	})
	mux.HandleFunc("GET /v1/models/download/j1", func(w http.ResponseWriter, _ *http.Request) {
		n := int(s.polls.Add(1)) - 1
		reply(w, s.states[min(n, len(s.states)-1)])
	})
	mux.HandleFunc("POST /v1/models/download/j1/pause", func(w http.ResponseWriter, _ *http.Request) {
		s.paused.Store(true)
		reply(w, models.Job{ID: "j1", State: models.StatePaused})
	})
	mux.HandleFunc("POST /v1/chat/completions", func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewDecoder(r.Body).Decode(&s.asked)
		fmt.Fprint(w, s.stream)
	})
	s.Server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer secret" {
			t.Errorf("%s %s without the token", r.Method, r.URL.Path)
		}
		mux.ServeHTTP(w, r)
	}))
	t.Cleanup(s.Close)
	return s
}

// at runs one command against the stub: what it printed, what it said, and
// how it ended.
func at(s *nodeStub, ctx context.Context, in, cmd string, args []string, from, model string) (string, string, error) {
	var out, say bytes.Buffer
	term := &terminal{base: s.URL, token: "secret", list: "../launcher/model-catalog.json",
		in: strings.NewReader(in), out: &out, say: &say, refresh: time.Millisecond}
	err := term.run(ctx, cmd, args, from, model)
	return out.String(), say.String(), err
}

func model(file string) string { return fmt.Sprintf(`{"id":%q,"size_bytes":532517120}`, file) }

func chunk(delta, finish string) string {
	return fmt.Sprintf("data: {\"choices\":[{\"delta\":%s,\"finish_reason\":%s}]}\n\n", delta, finish)
}

func TestGetTakesTheBestModelForThisComputer(t *testing.T) {
	s := stub(t)
	s.states = []models.Job{
		{ID: "j1", State: models.StateRunning, Downloaded: 3 << 30},
		{ID: "j1", State: models.StateDone},
	}
	_, say, err := at(s, context.Background(), "", "get", nil, "huggingface", "")
	if err != nil {
		t.Fatal(err)
	}
	if s.wanted.Filename != "Qwen3.5-9B-Q4_K_M.gguf" || len(s.wanted.SHA256) != 64 || s.wanted.AllowUnverified ||
		!strings.HasPrefix(s.wanted.URL, "https://huggingface.co/") {
		t.Errorf("asked for %+v", s.wanted)
	}
	if !strings.Contains(say, "Qwen3.5 9B") || !strings.Contains(say, "graphics memory") || !strings.Contains(say, "is ready") {
		t.Errorf("said %q", say)
	}
}

// A card that is there and can't be used is as good as none (#934). Which model
// it is then depends on the memory of the computer that the test runs on.
func TestGetCountsACardThatCantBeUsedAsNone(t *testing.T) {
	s := stub(t)
	s.notUsed = "Models run on the processor"
	s.states = []models.Job{{ID: "j1", State: models.StateDone}}
	_, say, err := at(s, context.Background(), "", "get", nil, "huggingface", "")
	if err != nil {
		t.Fatal(err)
	}
	if s.wanted.Filename == "" || s.wanted.Filename == "Qwen3.5-9B-Q4_K_M.gguf" || !strings.Contains(say, "this computer's processor") {
		t.Errorf("asked for %q, said %q", s.wanted.Filename, say)
	}
}

func TestGetByNameAndSite(t *testing.T) {
	s := stub(t)
	s.states = []models.Job{{ID: "j1", State: models.StateDone}}
	if _, _, err := at(s, context.Background(), "", "get", []string{"qwen3.5-0.8b"}, "modelscope", ""); err != nil {
		t.Fatal(err)
	}
	if s.wanted.Filename != small || !strings.HasPrefix(s.wanted.URL, "https://www.modelscope.cn/") {
		t.Errorf("asked for %+v", s.wanted)
	}
	if _, _, err := at(s, context.Background(), "", "get", []string{"nothing"}, "huggingface", ""); err == nil || !strings.Contains(err.Error(), `"nothing"`) {
		t.Errorf("an unknown name: %v", err)
	}
	s.have, s.wanted = model(small), models.Request{}
	if _, say, err := at(s, context.Background(), "", "get", []string{"qwen3.5-0.8b"}, "huggingface", ""); err != nil || !strings.Contains(say, "already") || s.wanted.URL != "" {
		t.Errorf("a model that is here: %v, %q, %+v", err, say, s.wanted)
	}
}

func TestGetSaysWhyThereIsNoModel(t *testing.T) {
	s := stub(t)
	s.refuse = "your organisation gets models only from its Coordinator"
	if _, _, err := at(s, context.Background(), "", "get", nil, "huggingface", ""); err == nil || err.Error() != s.refuse {
		t.Errorf("refused: %v", err)
	}
	s.refuse, s.states = "", []models.Job{{ID: "j1", State: models.StateFailed, Error: "sha256 mismatch"}}
	if _, say, err := at(s, context.Background(), "", "get", nil, "huggingface", ""); err == nil || !strings.Contains(err.Error(), "sha256 mismatch") || strings.Contains(say, "ready") {
		t.Errorf("failed: %v, %q", err, say)
	}
}

func TestGetFollowsADownloadThatRunsAlready(t *testing.T) {
	s := stub(t)
	s.running = []models.Job{{ID: "j1", State: models.StateRunning, Filename: small}}
	s.states = []models.Job{{ID: "j1", State: models.StateDone}}
	if _, _, err := at(s, context.Background(), "", "get", []string{"qwen3.5-0.8b"}, "huggingface", ""); err != nil || s.wanted.URL != "" {
		t.Errorf("%v, started %+v", err, s.wanted)
	}
}

func TestStoppingGetPausesTheDownload(t *testing.T) {
	s := stub(t)
	s.states = []models.Job{{ID: "j1", State: models.StateRunning, Downloaded: 1 << 20}}
	ctx, stop := context.WithCancel(context.Background())
	go func() {
		for s.polls.Load() < 3 {
			time.Sleep(time.Millisecond)
		}
		stop()
	}()
	if _, say, err := at(s, ctx, "", "get", nil, "huggingface", ""); err == nil || !s.paused.Load() || !strings.Contains(say, "Paused") {
		t.Errorf("%v, paused %v, %q", err, s.paused.Load(), say)
	}
}

func TestAskPrintsOnlyTheAnswer(t *testing.T) {
	s := stub(t)
	s.have = model(small)
	s.stream = ": waiting\n\n" + chunk(`{"reasoning_content":"Let me think"}`, "null") + chunk(`{"content":"Four"}`, "null") +
		chunk(`{"content":".\u001b[2J"}`, "null") + chunk(`{}`, `"stop"`) + "data: [DONE]\n\n"
	out, say, err := at(s, context.Background(), "", "ask", []string{"What", "is 2+2?"}, "", "")
	if err != nil || out != "Four.[2J\n" || say != "" {
		t.Errorf("%v, printed %q, said %q", err, out, say)
	}
	if fmt.Sprint(s.asked["messages"]) != "[map[content:What is 2+2? role:user]]" || s.asked["model"] != small {
		t.Errorf("asked %v", s.asked)
	}
	if _, _, err = at(s, context.Background(), "From a file\n", "ask", nil, "", "qwen3.5-0.8b"); err != nil || !strings.Contains(fmt.Sprint(s.asked), "From a file") {
		t.Errorf("standard input: %v, %v", err, s.asked)
	}
}

func TestAskSaysWhenThereIsNoCompleteAnswer(t *testing.T) {
	s := stub(t)
	s.have = model(small)
	for stream, want := range map[string]string{
		chunk(`{"content":"Fo"}`, "null"):                       "cut off",
		"data: {\"error\":{\"message\":\"out of memory\"}}\n\n": "out of memory",
		"data: nonsense\n\n":                                    "can't be read",
	} {
		s.stream = stream
		if _, _, err := at(s, context.Background(), "", "ask", []string{"x"}, "", ""); err == nil || !strings.Contains(err.Error(), want) {
			t.Errorf("%q: %v", stream, err)
		}
	}
	s.stream = chunk(`{"content":"Long"}`, `"length"`)
	if out, say, err := at(s, context.Background(), "", "ask", []string{"x"}, "", ""); err != nil || out != "Long\n" || !strings.Contains(say, "no room") {
		t.Errorf("too long: %v, %q, %q", err, out, say)
	}
}

func TestAskPicksTheModel(t *testing.T) {
	s := stub(t)
	s.stream = chunk(`{"content":"ok"}`, `"stop"`)
	ask := func(name string) error {
		_, _, err := at(s, context.Background(), "", "ask", []string{"x"}, "", name)
		return err
	}
	if err := ask(""); err == nil || !strings.Contains(err.Error(), "nettrades-node get") {
		t.Errorf("no model: %v", err)
	}
	s.have = model(small) + "," + model("other.gguf")
	if err := ask(""); err == nil || !strings.Contains(err.Error(), "--model") {
		t.Errorf("two models: %v", err)
	}
	if err := ask("missing"); err == nil || !strings.Contains(err.Error(), "missing") {
		t.Errorf("a model that isn't here: %v", err)
	}
	s.loaded = "other.gguf"
	if err := ask(""); err != nil || s.asked["model"] != "other.gguf" {
		t.Errorf("the loaded one: %v, %v", err, s.asked["model"])
	}
	if err := ask("qwen3.5-0.8b"); err != nil || s.asked["model"] != small {
		t.Errorf("by its name: %v, %v", err, s.asked["model"])
	}
	if _, _, err := at(s, context.Background(), " \n", "ask", nil, "", ""); err == nil || !strings.Contains(err.Error(), "no question") {
		t.Errorf("no question: %v", err)
	}
}

func TestStatusAndModels(t *testing.T) {
	s := stub(t)
	out, _, err := at(s, context.Background(), "", "status", nil, "", "")
	if err != nil || !strings.Contains(out, "version 1.2.3") || !strings.Contains(out, "A card, 8.0 GB") || !strings.Contains(out, "nettrades-node get") {
		t.Errorf("status: %v, %q", err, out)
	}
	s.have = model(small)
	out, _, err = at(s, context.Background(), "", "models", nil, "", "")
	here, there, _ := strings.Cut(out, "To download")
	if err != nil || !strings.Contains(here, "qwen3.5-0.8b") || strings.Contains(there, "qwen3.5-0.8b ") || strings.Count(there, "The best for this computer") != 1 {
		t.Errorf("models: %v, %q", err, out)
	}
	if _, _, err := at(s, context.Background(), "", "status", []string{"x"}, "", ""); err == nil {
		t.Error("too many arguments were accepted")
	}
}

func TestTerminalGoesOnlyToThisComputer(t *testing.T) {
	for _, addr := range []string{"192.168.1.5:47800", "0.0.0.0:47800", "node:47800"} {
		if code := terminalCmd("status", []string{"--addr", addr}); code != 2 {
			t.Errorf("%s: %d", addr, code)
		}
	}
}
