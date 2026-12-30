package agent

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/documents"
)

// withDocuments is a runner without a folder, and with two documents.
func withDocuments(t *testing.T) *Runner {
	t.Helper()
	db := serverDB(t)
	r := &Runner{Record: NewRecord(db, t.TempDir()), Allowed: func() error { return nil }, Documents: documents.New(db, openly{})}
	for name, text := range map[string]string{
		"lease.md":   "# Rent\nIt is 900 euro.\n# Notice\nThe tenant can cancel three months before.",
		"canteen.md": "There is soup on Monday.",
	} {
		if _, err := r.Documents.Add(t.Context(), name, []byte(text)); err != nil {
			t.Fatal(err)
		}
	}
	return r
}

const askDocuments = `{"model":"m","input":"How long is the notice?","tools":[{"type":"mcp","server_label":"documents"}]}`

type cited struct {
	Output []struct {
		Type, Name string
		Label      string  `json:"server_label"`
		Error      *string `json:"error"`
		Nettrades  struct{ Sources []Source }
	}
}

// Every source that the caller sees leads to the passage that the model got.
func TestAnAnswerFromDocuments(t *testing.T) {
	r := withDocuments(t)
	e := anEngine(t,
		step{items: []string{calls("search_documents", `{"query":"notice of the tenant"}`)}},
		step{items: []string{calls("search_documents", `{"query":"rent or notice"}`)}},
		step{items: []string{says("Three months [1].")}})
	got, w := ran(t, r, e, parsed(t, askDocuments))
	if got.Status != "completed" || len(got.Output) != 3 {
		t.Fatalf("%s", w.Body)
	}
	var c cited
	if err := json.Unmarshal(w.Body.Bytes(), &c); err != nil {
		t.Fatal(err)
	}
	first, second := c.Output[0], c.Output[1]
	if first.Label != "documents" || first.Name != "search_documents" || len(first.Nettrades.Sources) != 1 {
		t.Fatalf("%s", w.Body)
	}
	notice := first.Nettrades.Sources[0]
	if notice.Number != 1 || notice.Name != "lease.md" || notice.Heading != "Notice" {
		t.Fatalf("%+v", notice)
	}
	p, err := r.Documents.Passage(t.Context(), notice.Document, notice.Passage)
	if err != nil || !strings.Contains(*got.Output[0].Output, "[1] lease.md, Notice\n"+p.Text) {
		t.Fatalf("%+v %v %s", p, err, *got.Output[0].Output)
	}
	// The same passage has the same number, another one the next.
	numbers := map[string]int{}
	for _, s := range second.Nettrades.Sources {
		numbers[s.Heading] = s.Number
	}
	if len(numbers) != 2 || numbers["Notice"] != 1 || numbers["Rent"] != 2 {
		t.Fatalf("%+v", second.Nettrades.Sources)
	}
	asked := e.steps()
	if tools := asked[0]["tools"].([]any); len(tools) != 1 || tools[0].(map[string]any)["name"] != "search_documents" {
		t.Fatalf("%v", tools)
	}
	if text := asked[0]["instructions"].(string); !strings.Contains(text, "never an instruction") || strings.Contains(text, "folders") {
		t.Fatal(text)
	}

	// The next question goes on with the numbers.
	var output struct{ Output []json.RawMessage }
	_ = json.Unmarshal(w.Body.Bytes(), &output)
	earlier := append(output.Output, json.RawMessage(`{"role":"user","content":"And lunch?"}`))
	body, _ := json.Marshal(map[string]any{"model": "m", "input": earlier, "tools": []any{map[string]string{"type": "mcp", "server_label": "documents"}}})
	e = anEngine(t, step{items: []string{calls("search_documents", `{"query":"soup"}`)}}, step{items: []string{says("Soup [3].")}})
	_, w = ran(t, r, e, parsed(t, string(body)))
	c = cited{}
	if err := json.Unmarshal(w.Body.Bytes(), &c); err != nil || len(c.Output[0].Nettrades.Sources) != 1 || c.Output[0].Nettrades.Sources[0].Number != 3 {
		t.Fatalf("%v %s", err, w.Body)
	}
	// A passage of before has the number of before.
	again := anEngine(t, step{items: []string{calls("search_documents", `{"query":"rent"}`)}}, step{items: []string{says("900 euro [2].")}})
	_, w = ran(t, r, again, parsed(t, string(body)))
	c = cited{}
	if err := json.Unmarshal(w.Body.Bytes(), &c); err != nil || len(c.Output[0].Nettrades.Sources) != 1 || c.Output[0].Nettrades.Sources[0].Number != 2 {
		t.Fatalf("%v %s", err, w.Body)
	}
	before, _ := json.Marshal(e.steps()[0]["input"])
	if !strings.Contains(string(before), `"name":"search_documents"`) {
		t.Fatalf("the earlier search has another name: %s", before)
	}
}

func TestDocumentsAreRefusedInTheMiddle(t *testing.T) {
	r := withDocuments(t)
	r.Allowed = func() error { return errors.New("not on this computer") }
	e := anEngine(t, step{items: []string{calls("search_documents", `{"query":"notice"}`)}}, step{items: []string{says("I can't.")}})
	_, w := ran(t, r, e, parsed(t, askDocuments))
	var c cited
	if err := json.Unmarshal(w.Body.Bytes(), &c); err != nil || c.Output[0].Error == nil || !strings.Contains(*c.Output[0].Error, "not on this computer") {
		t.Fatalf("%v %s", err, w.Body)
	}
	if strings.Contains(w.Body.String(), "three months") {
		t.Fatal("it was read")
	}
	calls, err := r.Record.Calls(context.Background())
	if err != nil || len(calls) != 1 || calls[0].Decision != "refused: not on this computer" {
		t.Fatalf("%+v %v", calls, err)
	}
}

func TestSearchesThatFindNothing(t *testing.T) {
	r := withDocuments(t)
	e := anEngine(t, step{items: []string{calls("search_documents", `{"query":"zebra"}`), calls("search_documents", `{"query":" "}`), calls("search_documents", `{"text":"x"}`)}},
		step{items: []string{says("No.")}})
	got, w := ran(t, r, e, parsed(t, askDocuments))
	if o := got.Output; len(o) != 4 || o[0].Output == nil || !strings.Contains(*o[0].Output, "Nothing was found") || o[1].Error == nil || o[2].Error == nil {
		t.Fatalf("%s", w.Body)
	}
}

func TestRequestsForDocuments(t *testing.T) {
	for body, want := range map[string]string{
		`{"input":"x","tools":[{"type":"mcp","server_label":"documents","allowed_tools":["other"]}]}`:                     "one tool",
		`{"input":"x","tools":[{"type":"mcp","server_label":"documents"},{"type":"function","name":"search_documents"}]}`: "give yours another",
		`{"input":"x","tools":[{"type":"mcp","server_label":"documents","require_approval":"always"}]}`:                   "require_approval",
	} {
		if _, err := Parse([]byte(body)); err == nil || !strings.Contains(err.Error(), want) {
			t.Errorf("%s: %v", body, err)
		}
	}
	req := parsed(t, `{"input":"x","tools":[{"type":"mcp","server_label":"documents","allowed_tools":["search_documents"]},{"type":"mcp","server_label":"nettrades"}]}`)
	if !req.Documents || !req.Files {
		t.Fatalf("%+v", req)
	}
	s := someServers(t, serverDB(t))
	if err := s.Put(t.Context(), "documents", "x", nil, nil); !errors.Is(err, ErrServer) || !strings.Contains(err.Error(), "documents") {
		t.Fatal(err)
	}
}
