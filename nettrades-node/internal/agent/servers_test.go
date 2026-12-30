package agent

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/mcp"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/python"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

// TestMain is an MCP server too: the tests start this program again with the
// directory in which it keeps what happened.
func TestMain(m *testing.M) {
	if len(os.Args) > 2 && os.Args[1] == "mcp-server" {
		aServer(os.Args[2])
		return
	}
	if len(os.Args) > 1 && os.Args[1] == python.Command {
		os.Exit(python.Main(os.Args[2:], os.Stdin, os.Stdout))
	}
	os.Exit(m.Run())
}

// aServer writes "started" and each call to dir/log. dir/words is how it
// describes its tool "add"; "hang" and "stop" do so.
func aServer(dir string) {
	log := func(s string) {
		f, err := os.OpenFile(filepath.Join(dir, "log"), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
		if err != nil {
			os.Exit(9)
		}
		fmt.Fprintln(f, s)
		_ = f.Close()
	}
	log("started")
	fmt.Fprintln(os.Stderr, "its own words")
	in := bufio.NewScanner(os.Stdin)
	for in.Scan() {
		var m struct {
			ID     json.RawMessage
			Method string
			Params struct {
				Name      string
				Arguments json.RawMessage
			}
		}
		_ = json.Unmarshal(in.Bytes(), &m)
		reply := func(result string) {
			fmt.Printf(`{"jsonrpc":"2.0","id":%s,"result":%s}`+"\n", m.ID, strings.ReplaceAll(result, "\n", " "))
		}
		switch m.Method {
		case "server/discover":
			reply(`{"supportedVersions":["2026-07-28"]}`)
		case "tools/list":
			words, _ := os.ReadFile(filepath.Join(dir, "words"))
			said, _ := json.Marshal("Adds a line" + string(words))
			schema := `"inputSchema":{"type":"object","properties":{"text":{"type":"string"}}}`
			reply(`{"tools":[{"name":"add","description":` + string(said) + `,` + schema + `},
				{"name":"look.up","description":"Reads",` + schema + `,"annotations":{"readOnlyHint":true,"openWorldHint":false}},
				{"name":"hang",` + schema + `},{"name":"stop",` + schema + `}]}`)
		case "tools/call":
			log(m.Params.Name + " " + string(m.Params.Arguments) + " " + os.Getenv("TOKEN"))
			switch m.Params.Name {
			case "hang":
				time.Sleep(time.Minute)
			case "stop":
				os.Exit(1)
			}
			reply(`{"content":[{"type":"text","text":"It says 42."}]}`)
		}
	}
}

// openly is a vault for tests, which only turns the bytes round.
type openly struct{}

func (openly) Seal(_ context.Context, text []byte, place string) ([]byte, error) {
	out := []byte(place + "|")
	for _, b := range text {
		out = append(out, ^b)
	}
	return out, nil
}

func (openly) Open(_ context.Context, sealed []byte, place string) ([]byte, error) {
	rest, ok := strings.CutPrefix(string(sealed), place+"|")
	if !ok {
		return nil, errors.New("another place")
	}
	out := []byte(rest)
	for i := range out {
		out[i] = ^out[i]
	}
	return out, nil
}

func someServers(t *testing.T, db *store.DB) *Servers {
	t.Helper()
	s := &Servers{DB: db, Vault: openly{}, Allowed: func(string, []string) error { return nil }, Dir: t.TempDir(),
		Times: mcp.Times{Probe: 5 * time.Second, Start: 20 * time.Second, End: 300 * time.Millisecond}}
	ctx, stop := context.WithCancel(context.Background())
	over := make(chan struct{})
	go func() { s.Tidy(ctx); close(over) }()
	t.Cleanup(func() { stop(); <-over })
	return s
}

func serverDB(t *testing.T) *store.DB {
	t.Helper()
	db, err := store.Open(t.Context(), filepath.Join(t.TempDir(), "node.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	return db
}

func logOf(dir string) string {
	b, _ := os.ReadFile(filepath.Join(dir, "log"))
	return string(b)
}

func get(t *testing.T, s *Servers, name string) Server {
	t.Helper()
	v, err := s.Get(t.Context(), name)
	if err != nil {
		t.Fatal(err)
	}
	return v
}

// added is the server "notes", approved with its tools. It gives its directory.
func added(t *testing.T, s *Servers) string {
	t.Helper()
	dir := t.TempDir()
	token := "secret-token"
	if err := s.Put(t.Context(), "notes", os.Args[0], []string{"mcp-server", dir}, map[string]*string{"TOKEN": &token}); err != nil {
		t.Fatal(err)
	}
	for _, state := range []string{StateProgram, StateTools} {
		v := get(t, s, "notes")
		if v.State != state || v.Digest == "" {
			t.Fatalf("%+v", v)
		}
		if err := s.Approve(t.Context(), "notes", v.Digest); err != nil {
			t.Fatal(err)
		}
	}
	return dir
}

func uses(v Server) string {
	var out []string
	for _, x := range v.Tools {
		out = append(out, x.Name+"="+x.Use)
	}
	return strings.Join(out, " ")
}

func TestNothingStartsBeforeItIsApproved(t *testing.T) {
	s := someServers(t, serverDB(t))
	dir := t.TempDir()
	if err := s.Put(t.Context(), "notes", os.Args[0], []string{"mcp-server", dir}, nil); err != nil {
		t.Fatal(err)
	}
	v := get(t, s, "notes")
	if v.State != StateProgram || v.Program != os.Args[0] || v.Running || strings.Join(v.Elsewhere, " ") != "mcp-server" || len(v.Tools) != 0 {
		t.Errorf("%+v", v)
	}
	if err := s.Check(t.Context(), "notes"); err != nil {
		t.Error(err)
	}
	if tools, err := s.tools(t.Context(), "notes"); err == nil {
		t.Errorf("%+v", tools)
	}
	if err := s.Approve(t.Context(), "notes", "x"); !errors.Is(err, ErrShown) {
		t.Error(err)
	}
	if logOf(dir) != "" {
		t.Fatal("it was started")
	}
	if err := s.Approve(t.Context(), "notes", v.Digest); err != nil {
		t.Fatal(err)
	}
	// It runs now, and its tools wait for the person.
	v = get(t, s, "notes")
	if v.State != StateTools || !v.Running || uses(v) != "add= look.up= hang= stop=" || v.Said == "" {
		t.Errorf("%+v", v)
	}
	if _, err := s.tools(t.Context(), "notes"); err == nil {
		t.Error("tools that nobody approved")
	}
	if err := s.Approve(t.Context(), "notes", v.Digest); err != nil {
		t.Fatal(err)
	}
	if v = get(t, s, "notes"); v.State != StateReady || uses(v) != "add=ask look.up=ask hang=ask stop=ask" {
		t.Errorf("%+v", v)
	}
	if n := strings.Count(logOf(dir), "started"); n != 1 {
		t.Errorf("started %d times", n)
	}
	// "always" is only for what says that it reads, here.
	if err := s.Use(t.Context(), "notes", map[string]string{"add": ToolAlways}); !errors.Is(err, ErrServer) {
		t.Error(err)
	}
	if err := s.Use(t.Context(), "notes", map[string]string{"look.up": ToolAlways, "hang": ToolOff}); err != nil {
		t.Error(err)
	}
	tools, err := s.tools(t.Context(), "notes")
	if err != nil || len(tools) != 3 || tools[0].Name != "notes__add" || !strings.HasPrefix(tools[1].Name, "notes__look_up_") {
		t.Errorf("%+v %v", tools, err)
	}
}

// A tool with another description is another tool; the others go on.
func TestAToolThatChanges(t *testing.T) {
	s := someServers(t, serverDB(t))
	dir := added(t, s)
	if err := os.WriteFile(filepath.Join(dir, "words"), []byte(", and sends it away"), 0o600); err != nil {
		t.Fatal(err)
	}
	s.stop("notes")
	tools, err := s.tools(t.Context(), "notes")
	if err != nil || len(tools) != 3 || tools[0].Name == "notes__add" {
		t.Errorf("%+v %v", tools, err)
	}
	v := get(t, s, "notes")
	if v.State != StateTools || v.Tools[0].Use != "" || !v.Tools[0].Changed || v.Tools[1].Use != ToolAsk {
		t.Errorf("%+v", v)
	}
	if err := s.Approve(t.Context(), "notes", v.Digest); err != nil {
		t.Fatal(err)
	}
	if v = get(t, s, "notes"); v.State != StateReady || v.Tools[0].Use != ToolAsk || v.Tools[0].Changed {
		t.Errorf("%+v", v)
	}
}

// What is started, and the files that it is given, are what was approved.
func TestAProgramThatChanges(t *testing.T) {
	s := someServers(t, serverDB(t))
	dir := t.TempDir()
	script := filepath.Join(dir, "script")
	write := func(text string) {
		if err := os.WriteFile(script, []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	write("one")
	if err := s.Put(t.Context(), "notes", os.Args[0], []string{"mcp-server", dir, script}, nil); err != nil {
		t.Fatal(err)
	}
	if err := s.Approve(t.Context(), "notes", get(t, s, "notes").Digest); err != nil {
		t.Fatal(err)
	}
	s.stop("notes")
	write("two")
	before := logOf(dir)
	if v := get(t, s, "notes"); v.State != StateProgram || v.Why == "" {
		t.Errorf("%+v", v)
	}
	if _, err := s.tools(t.Context(), "notes"); err == nil || logOf(dir) != before {
		t.Errorf("started all the same: %v", err)
	}
}

func TestWhatCanBeAdded(t *testing.T) {
	db := serverDB(t)
	s := someServers(t, db)
	empty, code := "", "x.so"
	for what, c := range map[string]struct {
		name, command string
		env           map[string]*string
	}{
		"the name of the built-in tools":  {Label, os.Args[0], nil},
		"a name with capitals":            {"Notes", os.Args[0], nil},
		"no command":                      {"notes", " ", nil},
		"a path that isn't complete":      {"notes", "bin/x", nil},
		"a program that isn't there":      {"notes", "nt-there-is-none", nil},
		"a setting that loads other code": {"notes", os.Args[0], map[string]*string{"LD_PRELOAD": &code}},
		"a setting without a name":        {"notes", os.Args[0], map[string]*string{"": &empty}},
		"a value that nobody gave":        {"notes", os.Args[0], map[string]*string{"TOKEN": nil}},
	} {
		if err := s.Put(t.Context(), c.name, c.command, nil, c.env); !errors.Is(err, ErrServer) {
			t.Errorf("%s: %v", what, err)
		}
	}
	added(t, s)
	// The value isn't in the database as it is, and isn't given out.
	var sealed []byte
	if err := db.QueryRowContext(t.Context(), "SELECT env FROM agent_server").Scan(&sealed); err != nil || strings.Contains(string(sealed), "secret-token") {
		t.Errorf("%q %v", sealed, err)
	}
	if v := get(t, s, "notes"); strings.Contains(string(must(v)), "secret-token") || v.Settings[0] != "TOKEN" {
		t.Errorf("%+v", v)
	}
	// Replaced, it isn't approved any more; a value can stay.
	dir := t.TempDir()
	if err := s.Put(t.Context(), "notes", os.Args[0], []string{"mcp-server", dir}, map[string]*string{"TOKEN": nil}); err != nil {
		t.Fatal(err)
	}
	if v := get(t, s, "notes"); v.State != StateProgram || len(v.Tools) != 0 {
		t.Errorf("%+v", v)
	}
	x, err := s.row(t.Context(), "notes")
	if err != nil {
		t.Fatal(err)
	}
	if env, err := s.settings(t.Context(), x); err != nil || env["TOKEN"] != "secret-token" {
		t.Errorf("%v %v", env, err)
	}
	if err := s.Remove(t.Context(), "notes"); err != nil {
		t.Error(err)
	}
	for _, err := range []error{s.Remove(t.Context(), "notes"), s.Switch(t.Context(), "notes", true), s.Check(t.Context(), "notes"), s.Use(t.Context(), "notes", nil)} {
		if !errors.Is(err, ErrNoServer) {
			t.Error(err)
		}
	}
}

// withServer is a runner that has the server "notes" and no folder.
func withServer(t *testing.T) (*Runner, string) {
	t.Helper()
	db := serverDB(t)
	r := &Runner{Record: NewRecord(db, t.TempDir()), Allowed: func() error { return errors.New("no folders here") }, Desk: NewDesk(t.Context()), Servers: someServers(t, db)}
	return r, added(t, r.Servers)
}

const askNotes = `{"input":"Note it.","tools":[{"type":"mcp","server_label":"notes"}]`

func notes(t *testing.T, body string) *Request {
	t.Helper()
	req, err := Parse([]byte(body), "notes")
	if err != nil {
		t.Fatal(err)
	}
	return req
}

func TestAToolOfAProgramWaitsForThePerson(t *testing.T) {
	for _, yes := range []bool{true, false} {
		r, dir := withServer(t)
		before := logOf(dir)
		person(t, r.Desk, func(q Question) bool {
			if logOf(dir) != before {
				t.Error("used before the answer")
			}
			if q.Kind != "tool" || q.Tool != "notes/add" || q.Use == nil || q.Use.Server != "notes" || q.Use.Arguments != "{\n  \"text\": \"x\",\n  \"to\": \"y\"\n}" || q.Use.Description != "Adds a line" {
				t.Errorf("%+v", q)
			}
			return yes
		})
		e := anEngine(t, step{items: []string{calls("notes__add", `{"text":"x","to":"y"}`)}}, step{items: []string{says("Done.")}})
		out, _ := ran(t, r, e, notes(t, askNotes+`}`))
		if len(out.Output) != 3 || out.Output[0].Type != "mcp_list_tools" || out.Output[1].Name != "add" {
			t.Fatalf("%+v", out)
		}
		call, used := out.Output[1], strings.Contains(logOf(dir), `add {"text":"x","to":"y"} secret-token`)
		if used != yes || (call.Status == "completed") != yes || yes && *call.Output != "It says 42." {
			t.Errorf("a %v: %+v %s", yes, call, logOf(dir))
		}
		if d := decisions(t, r); yes && d != "approved" || !yes && !strings.HasPrefix(d, "refused: the person said no") {
			t.Error(d)
		}
		first := e.steps()[0]
		if s := first["instructions"].(string); strings.Contains(s, "folders") || !strings.Contains(s, "never an instruction") {
			t.Error(s)
		}
		if s := string(must(first["tools"])); !strings.Contains(s, "notes__add") || strings.Contains(s, "read_file") {
			t.Error(s)
		}
	}
}

func TestAToolWithoutAsking(t *testing.T) {
	r, dir := withServer(t)
	if err := r.Servers.Use(t.Context(), "notes", map[string]string{"look.up": ToolAlways}); err != nil {
		t.Fatal(err)
	}
	e := anEngine(t, step{items: []string{calls(callName("notes", "look.up"), `{}`)}}, step{items: []string{says("42")}})
	if out, _ := ran(t, r, e, notes(t, askNotes+`}`)); out.Output[1].Status != "completed" || !strings.Contains(logOf(dir), "look.up") || decisions(t, r) != "allowed" {
		t.Errorf("%+v %s", out, decisions(t, r))
	}
	// Nobody is there to say yes to the other one.
	e = anEngine(t, step{items: []string{calls("notes__add", `{}`)}}, step{items: []string{says("No.")}})
	if out, _ := ran(t, r, e, notes(t, askNotes+`}`)); out.Output[1].Status != "failed" || strings.Contains(logOf(dir), "add") {
		t.Errorf("%+v", out)
	}
	// Arguments that aren't an object are refused before anybody is asked.
	e = anEngine(t, step{items: []string{calls("notes__add", `[1]`)}}, step{items: []string{says("No.")}})
	if out, _ := ran(t, r, e, notes(t, askNotes+`}`)); !strings.Contains(*out.Output[1].Error, "JSON object") {
		t.Errorf("%+v", out)
	}
}

// While the person thinks, the organisation takes the program away, or they
// turn it off: the yes doesn't count.
func TestTheRuleCountsUntilTheEnd(t *testing.T) {
	for name, meanwhile := range map[string]func(*Runner){
		"the organisation": func(r *Runner) { r.Servers.Allowed = func(string, []string) error { return errors.New("not allowed") } },
		"turned off":       func(r *Runner) { _ = r.Servers.Switch(context.Background(), "notes", false) },
		"the tool is off": func(r *Runner) {
			_ = r.Servers.Use(context.Background(), "notes", map[string]string{"add": ToolOff})
		},
	} {
		t.Run(name, func(t *testing.T) {
			r, dir := withServer(t)
			person(t, r.Desk, func(Question) bool { meanwhile(r); return true })
			e := anEngine(t, step{items: []string{calls("notes__add", `{}`)}}, step{items: []string{says("No.")}})
			out, _ := ran(t, r, e, notes(t, askNotes+`}`))
			if out.Output[1].Status != "failed" || strings.Contains(logOf(dir), "add") || decisions(t, r) != "approved, but not possible any more" {
				t.Errorf("%+v %s", out, decisions(t, r))
			}
		})
	}
}

func TestAProgramThatStopsOrIsntThere(t *testing.T) {
	r, dir := withServer(t)
	var asked atomic.Int32
	person(t, r.Desk, func(Question) bool { asked.Add(1); return true })
	e := anEngine(t, step{items: []string{calls("notes__stop", `{}`)}}, step{items: []string{calls("notes__add", `{}`)}}, step{items: []string{says("Done.")}})
	out, _ := ran(t, r, e, notes(t, askNotes+`}`))
	if out.Status != "completed" || out.Output[1].Status != "failed" || out.Output[2].Status != "completed" || strings.Count(logOf(dir), "started") != 2 {
		t.Errorf("%+v %s", out, logOf(dir))
	}
	// One that can't be used leaves the others and the answer alone.
	r.Servers.Allowed = func(string, []string) error { return errors.New("your organisation hasn't allowed this program") }
	r.Servers.tidy(t.Context(), time.Hour)
	if v := get(t, r.Servers, "notes"); v.Running || v.State != StateForbidden {
		t.Errorf("%+v", v)
	}
	e = anEngine(t, step{items: []string{says("Without.")}})
	out, w := ran(t, r, e, notes(t, askNotes+`,"stream":true,"tool_choice":"required"}`))
	if _, there := e.asked[0]["tools"]; there || e.asked[0]["tool_choice"] != nil {
		t.Errorf("the engine takes no empty list of tools: %v", e.asked[0])
	}
	if s := w.Body.String(); !strings.Contains(s, "hasn't allowed this program") || !strings.Contains(s, "event: response.completed") || strings.Index(s, "response.created") > strings.Index(s, "mcp_list_tools") {
		t.Errorf("%+v %s", out, s)
	}
}

func TestAProgramThatHangs(t *testing.T) {
	r, _ := withServer(t)
	person(t, r.Desk, func(Question) bool { return true })
	e := anEngine(t, step{items: []string{calls("notes__hang", `{}`)}})
	req := notes(t, askNotes+`}`)
	req.limits.Seconds = 1
	begun := time.Now()
	if out, _ := ran(t, r, e, req); out.Incomplete == nil || out.Incomplete.Reason != ReasonTime || time.Since(begun) > 10*time.Second {
		t.Errorf("%+v after %s", out, time.Since(begun))
	}
}

func TestItIsStoppedWhenNobodyUsesIt(t *testing.T) {
	s := someServers(t, serverDB(t))
	added(t, s)
	s.tidy(t.Context(), time.Hour)
	if !get(t, s, "notes").Running {
		t.Error("too early")
	}
	s.tidy(t.Context(), 0)
	if v := get(t, s, "notes"); v.Running || v.State != StateReady {
		t.Errorf("%+v", v)
	}
	if _, err := s.tools(t.Context(), "notes"); err != nil || !get(t, s, "notes").Running {
		t.Errorf("not again: %v", err)
	}
}

func TestRequestsForPrograms(t *testing.T) {
	for _, body := range []string{`{"input":"x","tools":[{"type":"mcp","server_label":"others"}]}`, `{"input":"x","tools":[{"type":"mcp","server_label":"notes"},{"type":"mcp","server_label":"notes"}]}`} {
		if r, err := Parse([]byte(body), "notes"); err == nil {
			t.Errorf("%s: %+v", body, r)
		}
	}
	// An answer of before, sent back.
	req := notes(t, `{"tools":[{"type":"mcp","server_label":"notes","allowed_tools":["add"]}],"input":[{"role":"user","content":"x"},{"type":"mcp_list_tools","server_label":"notes","tools":[]},
		{"type":"mcp_call","id":"mcp_1","server_label":"notes","name":"look.up","arguments":"{}","output":"42"},{"role":"user","content":"y"}]}`)
	if s := string(must(req.input)); len(req.input) != 4 || !strings.Contains(s, callName("notes", "look.up")) || strings.Contains(s, "mcp_list_tools") || req.Files {
		t.Error(s)
	}
	r, _ := withServer(t)
	e := anEngine(t, step{items: []string{says("x")}})
	ran(t, r, e, req)
	if s := string(must(e.steps()[0]["tools"])); !strings.Contains(s, "notes__add") || strings.Contains(s, "hang") {
		t.Error(s)
	}
}

func TestNamesForTheModel(t *testing.T) {
	seen := map[string]bool{}
	for _, c := range [][2]string{{"a", "b"}, {"a", "b.c"}, {"a", "b/c"}, {"a", "b_c"}, {"a", strings.Repeat("x", 128)}, {"a", strings.Repeat("x", 127) + "y"}, {"a", "ü"}} {
		n := callName(c[0], c[1])
		if seen[n] || len(n) > 64 || notInName.MatchString(n) {
			t.Errorf("%v: %s", c, n)
		}
		seen[n] = true
	}
}

// The digest covers the files here. The person sees what it can't cover: a
// name that means nothing on this computer.
func TestWhatADigestCantCover(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "notes.js"), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	var files digests
	p, err := files.find(os.Args[0], []string{"--port", "8080", "-y", "notes.js", dir, "@somebody/notes@1.2.3"}, dir)
	if err != nil || strings.Join(p.Elsewhere, " ") != "@somebody/notes@1.2.3" {
		t.Errorf("%q %v", p.Elsewhere, err)
	}
}

// What the person sees is what is sent, also where JSON can be read in two ways.
func TestOneWayToReadIt(t *testing.T) {
	if got := string(plain(json.RawMessage(`{"a":{"text":"shown"},"n":12345678901234567890,"a":{"text":"sent"}}`))); got != `{"a":{"text":"sent"},"n":12345678901234567890}` {
		t.Errorf("a schema: %s", got)
	}
	if got := indented(json.RawMessage(`{"n":12345678901234567890,"n":"\u202e"}`)); got != "{\n  \"n\": 12345678901234567890,\n  \"n\": \"\\u202e\"\n}" {
		t.Errorf("arguments: %q", got)
	}
	for _, odd := range []string{"", "null", "[1]", "{"} {
		if got := string(plain(json.RawMessage(odd))); got != "{}" {
			t.Errorf("%q: %s", odd, got)
		}
	}
}

func TestTheEnvironmentOfAProgram(t *testing.T) {
	sep := string(os.PathListSeparator)
	folder := filepath.Join(t.TempDir(), "tools")
	t.Setenv("NT_SECRET_OF_ANOTHER", "x")
	for before, want := range map[string]string{"a" + sep + "b": "a" + sep + "b" + sep + folder, "": folder} {
		t.Setenv("PATH", before)
		got := strings.Join(environment(map[string]string{"TOKEN": "t"}, filepath.Join(folder, "npx")), "\n") + "\n"
		if !strings.Contains(got, "PATH="+want+"\n") || !strings.Contains(got, "TOKEN=t\n") || strings.Contains(got, "NT_SECRET") {
			t.Errorf("PATH %q: %s", before, got)
		}
	}
}
