package agent

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

// theEngine answers each step with the items of one of its steps, as
// llama-server does, and remembers what it was asked.
type theEngine struct {
	*httptest.Server
	mu    sync.Mutex
	asked []map[string]any
}

type step struct {
	items  []string
	status string // completed when empty
	code   int
	body   string
	tokens int
	hangs  bool
}

func says(text string) string {
	return fmt.Sprintf(`{"id":"msg_1","type":"message","role":"assistant","status":"completed","content":[{"type":"output_text","text":%q}]}`, text)
}

var callNumber int

func calls(tool, arguments string) string {
	callNumber++
	return fmt.Sprintf(`{"id":"fc_%d","type":"function_call","status":"completed","call_id":"call_%d","name":%q,"arguments":%q}`, callNumber, callNumber, tool, arguments)
}

// anEngine plays the steps; the last one again and again.
func anEngine(t *testing.T, steps ...step) *theEngine {
	e := &theEngine{}
	e.Server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body map[string]any
		_ = json.NewDecoder(r.Body).Decode(&body)
		e.mu.Lock()
		s := steps[min(len(e.asked), len(steps)-1)]
		e.asked = append(e.asked, body)
		e.mu.Unlock()
		if r.Header.Get("Authorization") != "Bearer engine-key" || r.URL.Path != "/v1/responses" {
			t.Errorf("%s with %q", r.URL.Path, r.Header.Get("Authorization"))
		}
		if s.code != 0 {
			w.WriteHeader(s.code)
			fmt.Fprint(w, s.body)
			return
		}
		send := func(kind, rest string) {
			fmt.Fprintf(w, "event: %s\ndata: {\"type\":%q,%s}\n\n", kind, kind, rest)
			w.(http.Flusher).Flush()
		}
		send("response.created", `"response":{"id":"resp_engine"}`)
		for i, it := range s.items {
			send("response.output_item.added", fmt.Sprintf(`"output_index":%d,"item":%s`, i, it))
			if strings.Contains(it, "function_call") {
				send("response.function_call_arguments.delta", fmt.Sprintf(`"output_index":%d,"delta":"{"`, i))
			} else {
				send("response.output_text.delta", fmt.Sprintf(`"output_index":%d,"delta":"x"`, i))
			}
			send("response.output_item.done", fmt.Sprintf(`"output_index":%d,"item":%s`, i, it))
		}
		if s.hangs {
			<-r.Context().Done()
			return
		}
		status, details := "completed", "null"
		if s.status != "" {
			status, details = s.status, `{"reason":"max_output_tokens"}`
		}
		send("response."+status, fmt.Sprintf(`"response":{"status":%q,"model":"m.gguf","incomplete_details":%s,"output":[%s],"usage":{"input_tokens":10,"output_tokens":%d,"total_tokens":%d}}`,
			status, details, strings.Join(s.items, ","), max(s.tokens, 1), 10+max(s.tokens, 1)))
	}))
	t.Cleanup(e.Close)
	return e
}

func (e *theEngine) steps() []map[string]any {
	e.mu.Lock()
	defer e.mu.Unlock()
	return e.asked
}

func aRunner(t *testing.T, files map[string]string) *Runner {
	t.Helper()
	db, err := store.Open(context.Background(), filepath.Join(t.TempDir(), "node.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	r := &Runner{Record: NewRecord(db, t.TempDir()), Allowed: func() error { return nil }}
	r.Record.home = ""
	f := put(t, files)
	if err := r.Record.Choose(context.Background(), []string{f.Path}); err != nil {
		t.Fatal(err)
	}
	return r
}

// folder is the name of the one chosen folder.
func folder(t *testing.T, r *Runner) string {
	t.Helper()
	all, err := r.Record.Folders(context.Background())
	if err != nil || len(all) != 1 {
		t.Fatalf("%v %v", all, err)
	}
	return all[0].Name
}

type result struct {
	Status     string
	Incomplete *reason `json:"incomplete_details"`
	Error      *struct{ Message string }
	Output     []struct {
		Type, Name, Status, Arguments, ID string
		Output, Error                     *string
	}
	Usage usage
}

func parsed(t *testing.T, body string) *Request {
	t.Helper()
	req, err := Parse([]byte(body))
	if err != nil || req == nil {
		t.Fatalf("%v %v", req, err)
	}
	return req
}

func ran(t *testing.T, r *Runner, e *theEngine, req *Request) (result, *httptest.ResponseRecorder) {
	t.Helper()
	w := httptest.NewRecorder()
	r.Run(context.Background(), w, req, Engine{e.URL, "engine-key"}, "launcher")
	var out result
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil && !req.Stream {
		t.Fatalf("%v: %s", err, w.Body)
	}
	return out, w
}

const question = `{"input":"What is the budget?","tools":[{"type":"mcp","server_label":"nettrades"}]`

func TestItLooksThingsUpAndAnswers(t *testing.T) {
	r := aRunner(t, map[string]string{"plan.txt": "The budget is 10"})
	name := folder(t, r)
	e := anEngine(t, step{items: []string{calls("search_files", `{"text":"budget"}`), calls("read_file", `{"path":"`+name+`/none.txt"}`)}, tokens: 5}, step{items: []string{says("It is 10.")}, tokens: 7})
	out, _ := ran(t, r, e, parsed(t, question+`,"instructions":"Be short.","tool_choice":"required","temperature":0.5}`))
	if out.Status != "completed" || len(out.Output) != 3 || out.Usage.Output != 12 || out.Usage.Total != 32 {
		t.Fatalf("%+v", out)
	}
	if c := out.Output[0]; c.Type != "mcp_call" || c.Status != "completed" || c.Output == nil || !strings.Contains(*c.Output, "line 1: The budget is 10") || c.Error != nil {
		t.Errorf("the call: %+v", c)
	}
	if c := out.Output[1]; c.Status != "failed" || c.Error == nil || !strings.Contains(*c.Error, "there is no file") || c.Output != nil {
		t.Errorf("the call for a file that isn't there: %+v", c)
	}
	asked := e.steps()
	if len(asked) != 2 || asked[0]["tool_choice"] != "required" || asked[1]["tool_choice"] != nil || asked[1]["temperature"] != 0.5 {
		t.Fatalf("what the engine was asked: %v", asked)
	}
	if s := asked[0]["instructions"].(string); !strings.HasPrefix(s, "Be short.") || !strings.Contains(s, name+"/") || strings.Contains(s, filepath.Dir(r.mustPath(t))) {
		t.Errorf("the instructions: %q", s)
	}
	input := asked[1]["input"].([]any)
	last := input[len(input)-1].(map[string]any)
	if len(input) != 5 || last["type"] != "function_call_output" || !strings.HasPrefix(last["output"].(string), "Error: ") {
		t.Errorf("the second step: %v", input)
	}
	record, err := r.Record.Calls(context.Background())
	if err != nil || len(record) != 2 || record[1].Tool != "search_files" || record[1].Decision != "allowed" || record[1].Caller != "launcher" ||
		record[1].Arguments != Digest([]byte(`{"text":"budget"}`)) || record[0].Run != record[1].Run {
		t.Errorf("the record: %+v %v", record, err)
	}
}

func (r *Runner) mustPath(t *testing.T) string {
	all, err := r.Record.Folders(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	return all[0].Path
}

// A run ends at each of its limits, and says which one.
func TestTheLimits(t *testing.T) {
	again := step{items: []string{calls("list_files", `{}`)}, tokens: 10}
	for name, c := range map[string]struct {
		more   string
		change func(*Request)
		steps  []step
		reason string
		asked  int
		calls  int
	}{
		"calls":             {`,"max_tool_calls":2}`, nil, []step{again}, ReasonCalls, 3, 2},
		"tokens, by us":     {`,"max_output_tokens":25}`, nil, []step{again}, ReasonTokens, 3, 3},
		"tokens, by engine": {`,"max_output_tokens":25}`, nil, []step{{items: again.items, status: "incomplete"}}, ReasonTokens, 1, 0},
		"time":              {`}`, func(r *Request) { r.limits.Seconds = 1 }, []step{again, {items: again.items, hangs: true}}, ReasonTime, 2, 1},
		"context":           {`}`, nil, []step{again, {code: 400, body: `{"error":{"type":"exceed_context_size_error"}}`}}, ReasonContext, 2, 1},
	} {
		t.Run(name, func(t *testing.T) {
			r := aRunner(t, nil)
			e := anEngine(t, c.steps...)
			req := parsed(t, question+c.more)
			if c.change != nil {
				c.change(req)
			}
			out, _ := ran(t, r, e, req)
			record, _ := r.Record.Calls(context.Background())
			if out.Status != "incomplete" || out.Incomplete == nil || out.Incomplete.Reason != c.reason || len(e.steps()) != c.asked || len(record) != c.calls {
				t.Errorf("%+v %+v, %d steps, %d calls", out, out.Incomplete, len(e.steps()), len(record))
			}
			if got := e.steps()[0]["max_output_tokens"].(float64); got > float64(DefaultLimits.Tokens) {
				t.Errorf("%v tokens allowed", got)
			}
		})
	}
	if req := parsed(t, question+`,"max_tool_calls":1000,"max_output_tokens":1000000}`); req.limits != DefaultLimits {
		t.Errorf("a request made a limit larger: %+v", req.limits)
	}
}

func TestItStopsWhenTheCallerGoes(t *testing.T) {
	r := aRunner(t, nil)
	e := anEngine(t, step{items: []string{calls("list_files", `{}`)}, hangs: true})
	ctx, stop := context.WithCancel(context.Background())
	time.AfterFunc(200*time.Millisecond, stop)
	begun := time.Now()
	r.Run(ctx, httptest.NewRecorder(), parsed(t, question+`}`), Engine{e.URL, "engine-key"}, "launcher")
	if record, _ := r.Record.Calls(context.Background()); time.Since(begun) > 2*time.Second || len(record) != 0 {
		t.Errorf("%v, %d calls", time.Since(begun), len(record))
	}
}

// The tools are turned off while a run is on its way: no other call is made,
// and the record says that it was refused.
func TestTurnedOffInTheMiddle(t *testing.T) {
	r := aRunner(t, map[string]string{"a.txt": "x"})
	n := 0
	r.Allowed = func() error {
		if n++; n > 1 {
			return errors.New("not any more")
		}
		return nil
	}
	e := anEngine(t, step{items: []string{calls("list_files", `{}`)}})
	out, _ := ran(t, r, e, parsed(t, question+`}`))
	record, _ := r.Record.Calls(context.Background())
	if out.Status != "failed" || out.Error == nil || out.Error.Message != "not any more" || len(e.steps()) != 1 ||
		len(record) != 1 || record[0].Decision != "refused: not any more" || out.Output[0].Output != nil {
		t.Errorf("%+v, %+v", out, record)
	}
}

func TestACallThatCantBeRecordedIsntMade(t *testing.T) {
	r := aRunner(t, nil)
	if _, err := r.Record.db.Exec("DROP TABLE agent_call"); err != nil {
		t.Fatal(err)
	}
	e := anEngine(t, step{items: []string{calls("list_files", `{}`)}}, step{items: []string{says("Sorry.")}})
	if out, _ := ran(t, r, e, parsed(t, question+`}`)); out.Output[0].Error == nil || !strings.Contains(*out.Output[0].Error, "can't be recorded") {
		t.Errorf("%+v", out)
	}
}

// The caller's own tools: the run ends, and goes on with the next request.
func TestTheCallersOwnTools(t *testing.T) {
	r := aRunner(t, nil)
	e := anEngine(t, step{items: []string{calls("list_files", `{}`), calls("weather", `{"city":"Rome"}`)}}, step{items: []string{says("Sunny.")}})
	tools := `"tools":[{"type":"mcp","server_label":"nettrades","allowed_tools":["list_files"]},{"type":"function","name":"weather","parameters":{}}]`
	out, w := ran(t, r, e, parsed(t, `{"input":[{"role":"user","content":"Hi"}],`+tools+`}`))
	if out.Status != "completed" || len(out.Output) != 2 || out.Output[0].Type != "mcp_call" || out.Output[1].Type != "function_call" || len(e.steps()) != 1 {
		t.Fatalf("%+v", out)
	}
	if n := len(e.steps()[0]["tools"].([]any)); n != 2 {
		t.Errorf("%d tools were offered", n)
	}
	var whole struct{ Output []json.RawMessage }
	_ = json.Unmarshal(w.Body.Bytes(), &whole)
	input := append([]json.RawMessage{json.RawMessage(`{"role":"user","content":"Hi"}`)}, whole.Output...)
	input = append(input, json.RawMessage(`{"type":"function_call_output","call_id":"x","output":"25 degrees"}`))
	if out, _ := ran(t, r, e, parsed(t, `{"input":`+string(must(input))+`,`+tools+`}`)); out.Status != "completed" {
		t.Errorf("%+v", out)
	}
	var kinds []string
	for _, it := range e.steps()[1]["input"].([]any) {
		kinds = append(kinds, fmt.Sprint(it.(map[string]any)["type"]))
	}
	if got := strings.Join(kinds, " "); got != "<nil> function_call function_call_output function_call function_call_output" {
		t.Errorf("the next request: %s", got)
	}
}

func TestTheStream(t *testing.T) {
	r := aRunner(t, nil)
	e := anEngine(t, step{items: []string{says("Let me look."), calls("list_files", `{}`)}}, step{items: []string{says("Done.")}})
	_, w := ran(t, r, e, parsed(t, question+`,"stream":true}`))
	var got []string
	for i, block := range strings.Split(strings.TrimSpace(w.Body.String()), "\n\n") {
		var ev struct {
			Type  string
			Index *int `json:"output_index"`
			N     int  `json:"sequence_number"`
			Item  struct{ Type, Status string }
		}
		if err := json.Unmarshal([]byte(block[strings.Index(block, "data: ")+6:]), &ev); err != nil || ev.N != i {
			t.Fatalf("%v, number %d: %s", err, ev.N, block)
		}
		line := strings.TrimPrefix(ev.Type, "response.")
		if ev.Index != nil {
			line += fmt.Sprintf(" %d %s", *ev.Index, ev.Item.Type+ev.Item.Status)
		}
		got = append(got, strings.TrimSpace(line))
	}
	want := []string{"created", "in_progress", "output_item.added 0 messagecompleted", "output_text.delta 0", "output_item.done 0 messagecompleted",
		"output_item.added 1 mcp_callin_progress", "mcp_call_arguments.done 1", "mcp_call.in_progress 1", "mcp_call.completed 1", "output_item.done 1 mcp_callcompleted",
		"output_item.added 2 messagecompleted", "output_text.delta 2", "output_item.done 2 messagecompleted", "completed"}
	if strings.Join(got, "\n") != strings.Join(want, "\n") {
		t.Errorf("%s", strings.Join(got, "\n"))
	}
	if w.Header().Get("Content-Type") != "text/event-stream" {
		t.Error(w.Header())
	}
}

func TestWhatTheEngineRefuses(t *testing.T) {
	r := aRunner(t, nil)
	_, w := ran(t, r, anEngine(t, step{code: 400, body: `{"error":{"message":"too long"}}`}), parsed(t, question+`,"stream":true}`))
	if w.Code != 400 || !strings.Contains(w.Body.String(), "too long") {
		t.Errorf("%d %s", w.Code, w.Body)
	}
	out, _ := ran(t, r, anEngine(t, step{items: []string{calls("list_files", `{}`)}}, step{code: 500, body: "{}"}), parsed(t, question+`}`))
	if out.Status != "failed" || len(out.Output) != 1 || out.Error.Message != "the engine answered 500" {
		t.Errorf("%+v", out)
	}
}

func TestRequests(t *testing.T) {
	for _, body := range []string{`{"input":"x"}`, `{"input":"x","tools":[{"type":"function","name":"read_file"}]}`, `{"input":"x","tools":"y"}`} {
		if r, err := Parse([]byte(body)); r != nil || err != nil {
			t.Errorf("%s: %v %v", body, r, err)
		}
	}
	mine := `{"type":"mcp","server_label":"nettrades"`
	for _, body := range []string{`{`, `{"input":"x","tools":[{"type":"mcp","server_label":"other"}]}`, `{"input":"x","tools":[` + mine + `,"allowed_tools":["rm"]}]}`,
		`{"input":"x","tools":[` + mine + `,"allowed_tools":5}]}`, `{"input":"x","tools":[` + mine + `,"require_approval":"always"}]}`,
		`{"input":"x","tools":[{"type":"function","name":"read_file"},` + mine + `}]}`, `{"tools":[` + mine + `}]}`, `{"input":[],"tools":[` + mine + `}]}`,
		`{"input":"x","max_tool_calls":0,"tools":[` + mine + `}]}`} {
		if r, err := Parse([]byte(body)); err == nil {
			t.Errorf("%s: %+v", body, r)
		}
	}
	r := parsed(t, `{"input":"x","tools":[`+mine+`,"allowed_tools":{"tool_names":["read_file"]},"require_approval":"never"}]}`)
	if len(r.Tools) != 1 || r.Tools[0].Name != "read_file" {
		t.Errorf("%+v", r.Tools)
	}
}
