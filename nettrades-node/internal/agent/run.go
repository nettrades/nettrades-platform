// =============================================================================
// FILE: nettrades-node/internal/agent/run.go
// PURPOSE:
//
//	The loop of the assistant (#645, ADR-050 decision 1): the model writes,
//	asks for a tool, gets its answer and goes on, until it has answered the
//	person.
//
//	- It ends at the first of its limits (calls of tools, tokens, time), and
//	  the answer says which: status "incomplete" with the reason
//	  max_tool_calls, max_output_tokens or max_time. The reason max_context
//	  says that what was read has no room any more.
//	- A slow computer has 30 minutes instead of 10 (#934): the same model answers
//	  as well there, and later.
//	- It ends at once when the caller has gone. When the tools are turned off
//	  while it runs, the next call isn't made.
//	- Each call is written down before it runs (record.go).
//	- A change is made only when the person has said yes to it (desk.go). The
//	  time that they take doesn't count. After a no, the run asks for no other
//	  change.
//	- The caller sees one answer: the events of all steps in one stream, and
//	  each call as an item "mcp_call", as OpenAI's Responses API has it.
//	- Only the local engine is asked. Nothing leaves this computer.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package agent

import (
	"bufio"
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/documents"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/python"
)

// Why a run ended without being complete.
const (
	ReasonCalls   = "max_tool_calls"
	ReasonTokens  = "max_output_tokens"
	ReasonTime    = "max_time"
	ReasonContext = "max_context"
)

const maxEvent = 32 << 20 // bytes of one event of the engine

// Runner runs requests.
type Runner struct {
	Record *Record
	// Allowed says why the tools can't be used now; nil: they can. It is
	// asked before every call.
	Allowed func() error
	// Changes says why files can't be changed now; nil: they can, where the
	// person allowed it. It counts besides Allowed.
	Changes func() error
	// Desk is where the person is asked. Without one nothing is changed.
	Desk *Desk
	// Servers are the programs with tools that the person added; nil: none.
	Servers *Servers
	// Documents are the ones that the person added; nil: none.
	Documents *documents.Store
	// Python runs code in a sandbox; nil: this NODE can't.
	Python *python.Runner
	Client *http.Client // nil: http.DefaultClient
}

// Engine is where the local model answers.
type Engine struct{ Base, Key string }

type run struct {
	*Runner
	*Request
	id      string
	caller  string
	out     events
	output  []json.RawMessage // items, as the caller gets them
	model   json.RawMessage
	started time.Time
	usage   usage
	calls   int
	open    []int // calls that the caller saw begin, and that weren't made
	ended   bool
	refused bool // the person said no to a change, or didn't answer
	clock   *clock
	pace    pace
	cited   map[string][]Source // by call
}

type usage struct {
	Input   int `json:"input_tokens"`
	Output  int `json:"output_tokens"`
	Total   int `json:"total_tokens"`
	Details struct {
		Cached int `json:"cached_tokens"`
	} `json:"input_tokens_details"`
}

// answer is the engine's response, at the end of a step.
type answer struct {
	Status     string            `json:"status"`
	Model      json.RawMessage   `json:"model"`
	Output     []json.RawMessage `json:"output"`
	Usage      usage             `json:"usage"`
	Incomplete *reason           `json:"incomplete_details"`
	Error      json.RawMessage   `json:"error"`
}

type reason struct {
	Reason string `json:"reason"`
}

// Run answers req. caller is who asked, for the record.
func (r *Runner) Run(ctx context.Context, w http.ResponseWriter, req *Request, engine Engine, caller string) {
	id := make([]byte, 12)
	_, _ = rand.Read(id)
	n := &run{Runner: r, Request: req, id: hex.EncodeToString(id), caller: caller, started: time.Now(), out: events{w: w, on: req.Stream}}
	limited, stop := context.WithCancelCause(ctx)
	defer stop(nil)
	n.clock = &clock{left: time.Duration(req.limits.Seconds) * time.Second}
	n.clock.end = func() {
		if more := time.Duration(req.limits.More) * time.Second; more > 0 && n.pace.slow() && n.clock.add(more) {
			return
		}
		stop(errTime)
	}
	n.clock.run()
	defer n.clock.pause()
	lists := n.servers(limited)
	if n.Request.Documents {
		n.Tools = append(n.Tools, searchDocuments)
	}
	if n.Request.Python {
		n.Tools = append(n.Tools, runPython)
	}
	if ctx.Err() != nil {
		return // the caller has gone
	}
	for step := 0; ; step++ {
		folders, err := n.folders(limited)
		if err != nil {
			n.fail(err.Error())
			return
		}
		n.pace.begin()
		got, err := n.ask(limited, engine, n.step(folders, req.limits.Tokens-n.usage.Output, step > 0), lists)
		n.pace.end(got)
		lists = nil
		var refused *refusal
		switch {
		case ctx.Err() != nil:
			return // the caller has gone
		case errors.Is(context.Cause(limited), errTime):
			n.end("incomplete", ReasonTime, nil)
			return
		case errors.As(err, &refused) && step == 0:
			refused.write(w) // the engine's own words
			return
		case errors.As(err, &refused) && bytes.Contains(refused.body, []byte("exceed_context_size_error")):
			n.end("incomplete", ReasonContext, nil)
			return
		case err != nil:
			n.fail(err.Error())
			return
		}
		if n.again(limited, got) {
			continue
		}
		if !n.ended && ctx.Err() == nil {
			n.end("incomplete", ReasonTime, nil)
		}
		return
	}
}

// CanChange says why files can't be changed now; nil: they can, in a folder
// where the person allowed it.
func (r *Runner) CanChange() error {
	if r.Changes == nil || r.Desk == nil {
		return errors.New("this NODE can't ask you, so the assistant can't change files")
	}
	return r.Changes()
}

func (n *run) folders(ctx context.Context) ([]Folder, error) {
	if !n.Files {
		return nil, nil
	}
	if err := n.Allowed(); err != nil {
		return nil, err
	}
	folders, err := n.Record.Folders(ctx)
	if err == nil && len(folders) == 0 {
		err = errors.New("no folder is chosen any more")
	}
	if n.CanChange() != nil {
		for i := range folders {
			folders[i].Changes = false
		}
	}
	return folders, err
}

// maxOffered tools of programs in one run: each takes room that the answer needs.
const maxOffered = 60

// servers starts the programs that the request asks for, and adds their tools.
// The caller gets a list for each, as OpenAI's Responses API has it; one that
// doesn't work has an error there, and the run goes on without it.
func (n *run) servers(ctx context.Context) []json.RawMessage {
	lists := []json.RawMessage{} // never nil: this is the first step
	n.Tools = slices.Clone(n.Tools)
	offered := 0
	for _, w := range n.Request.servers {
		tools, err := n.Servers.tools(ctx, w.name)
		if err == nil && w.only != nil {
			tools = slices.DeleteFunc(tools, func(t Tool) bool { return !slices.Contains(w.only, t.server.Name) })
		}
		if offered += len(tools); err == nil && offered > maxOffered {
			err = fmt.Errorf("there are more than %d tools in this request; turn some off", maxOffered)
		}
		list := map[string]any{"type": "mcp_list_tools", "id": "mcpl_" + n.id + "_" + w.name, "server_label": w.name, "tools": []any{}, "error": nil}
		if err != nil {
			list["error"] = err.Error()
		} else {
			shown := []map[string]any{}
			for _, t := range tools {
				shown = append(shown, map[string]any{"name": t.server.Name, "description": t.Description, "input_schema": t.Parameters})
			}
			list["tools"] = shown
			n.Tools = append(n.Tools, tools...)
		}
		lists = append(lists, must(list))
	}
	return lists
}

var errTime = errors.New("the time of the run is over")

// clock is the time of a run. It stands still while the person is asked.
type clock struct {
	mu    sync.Mutex // the timer ends it from another goroutine
	left  time.Duration
	since time.Time
	timer *time.Timer
	runs  bool // false while the person is asked
	added bool
	end   func()
}

func (c *clock) run() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.runs, c.since, c.timer = true, time.Now(), time.AfterFunc(c.left, c.end)
}

func (c *clock) pause() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.timer.Stop()
	c.runs = false
	c.left = max(c.left-time.Since(c.since), 0)
}

// add gives more time, once. false: it had that already.
func (c *clock) add(more time.Duration) bool {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.added {
		return false
	}
	c.added, c.left = true, c.left+more
	if c.runs { // else run starts it with what is left
		c.timer = time.AfterFunc(max(c.left-time.Since(c.since), 0), c.end)
	}
	return true
}

// slowBelow is how many tokens a second a computer writes at least that isn't
// slow. A person reads about five words in a second.
const slowBelow = 10

// pace is how quickly the model works here. Reading counts too: it takes most of
// the time when documents are long, and is about twenty times as quick as writing.
type pace struct {
	mu      sync.Mutex
	at      time.Time // the step that is on its way
	took    time.Duration
	written float64
	steps   int
}

func (p *pace) begin() {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.at = time.Now()
}

func (p *pace) end(got *answer) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if got != nil {
		p.took += time.Since(p.at)
		p.written += float64(got.Usage.Output) + float64(max(got.Usage.Input-got.Usage.Details.Cached, 0))/20
		p.steps++
	}
	p.at = time.Time{}
}

// slow: what the model has done so far took long. So did a first step that hasn't
// ended when the time is over.
func (p *pace) slow() bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.steps == 0 {
		return !p.at.IsZero()
	}
	return p.written/max(p.took.Seconds(), 0.001) < slowBelow
}

// again takes the answer of a step, makes the calls that the model asked for,
// and says whether it goes on. When it doesn't, the run has ended, except at
// its time.
func (n *run) again(ctx context.Context, got *answer) bool {
	n.model = got.Model
	n.usage.Input += got.Usage.Input
	n.usage.Output += got.Usage.Output
	n.usage.Total += got.Usage.Total
	n.usage.Details.Cached += got.Usage.Details.Cached

	offset := len(n.output)
	mine, theirs := []int{}, false
	for i, raw := range got.Output {
		var it item
		_ = json.Unmarshal(raw, &it)
		switch {
		case it.Type == "function_call" && n.isMine(it.Name):
			mine = append(mine, i)
			raw = must(n.call(it, "incomplete", "", errors.New("the run ended before this")))
		case it.Type == "function_call":
			theirs = true
		}
		n.output = append(n.output, raw)
	}
	for _, i := range mine {
		n.open = append(n.open, offset+i)
	}
	switch {
	case got.Status == "failed":
		n.end("failed", "", got.Error)
		return false
	case got.Status == "incomplete":
		why := ReasonTokens
		if got.Incomplete != nil {
			why = got.Incomplete.Reason
		}
		n.end("incomplete", why, nil)
		return false
	case len(mine) == 0:
		n.end("completed", "", nil)
		return false
	}
	n.input = append(n.input, got.Output...)
	for _, i := range mine {
		if n.calls == n.limits.Calls {
			n.end("incomplete", ReasonCalls, nil)
			return false
		}
		n.calls++
		var it item
		_ = json.Unmarshal(got.Output[i], &it)
		text, err := n.use(ctx, it)
		if ctx.Err() != nil {
			return false
		}
		status := "completed"
		if err != nil {
			status = "failed"
		}
		done := must(n.call(it, status, text, err))
		n.output[offset+i] = done
		n.open = n.open[1:]
		n.out.send("response.mcp_call."+status, map[string]any{"item_id": "mcp_" + it.CallID, "output_index": offset + i})
		n.out.send("response.output_item.done", map[string]any{"output_index": offset + i, "item": done})
		if err != nil {
			text = "Error: " + err.Error()
		}
		n.input = append(n.input, must(map[string]string{"type": "function_call_output", "call_id": it.CallID, "output": text}))
	}
	switch {
	case theirs:
		n.end("completed", "", nil)
		return false
	case n.usage.Output >= n.limits.Tokens:
		n.end("incomplete", ReasonTokens, nil)
		return false
	}
	return true
}

func (n *run) isMine(name string) bool {
	return slices.ContainsFunc(n.Tools, func(t Tool) bool { return t.Name == name })
}

// call is a call as the caller sees it.
func (n *run) call(it item, status, output string, err error) map[string]any {
	label, name := Label, it.Name
	if i := slices.IndexFunc(n.Tools, func(t Tool) bool { return t.Name == it.Name }); i >= 0 && n.Tools[i].server != nil {
		label, name = n.Tools[i].server.label, n.Tools[i].server.Name
	}
	switch it.Name {
	case searchDocuments.Name:
		label = DocumentsLabel
	case runPython.Name:
		label = CodeLabel
	}
	c := map[string]any{"type": "mcp_call", "id": "mcp_" + it.CallID, "server_label": label, "name": name,
		"arguments": it.Arguments, "status": status, "output": nil, "error": nil}
	if err != nil {
		c["error"] = err.Error()
	} else if status == "completed" {
		c["output"] = output
	}
	if found := n.cited[it.CallID]; len(found) > 0 {
		c["nettrades"] = map[string]any{"sources": found}
	}
	return c
}

// use makes one call. It is written down first, also when it isn't allowed.
func (n *run) use(ctx context.Context, it item) (string, error) {
	t := n.Tools[slices.IndexFunc(n.Tools, func(t Tool) bool { return t.Name == it.Name })]
	if t.server != nil {
		return n.outside(ctx, it, t.server)
	}
	if t.Name == searchDocuments.Name {
		return n.search(ctx, it)
	}
	if t.Name == runPython.Name {
		return n.code(ctx, it)
	}
	folders, refused := n.folders(ctx)
	if refused == nil && t.prepare != nil {
		return n.change(ctx, it, t, folders)
	}
	decision := "allowed"
	if refused != nil {
		decision = "refused: " + refused.Error()
	}
	if err := n.write(ctx, it, decision); err != nil {
		return "", err
	}
	if refused != nil {
		return "", refused
	}
	text, err := t.run(ctx, folders, json.RawMessage(it.Arguments))
	if err == nil && n.Request.Python && t.Name == "read_file" {
		text = beginning(it.Arguments, text)
	}
	return text, err
}

// write writes a call down. A run whose caller has gone is written down too.
func (n *run) write(ctx context.Context, it item, decision string) error {
	if err := n.Record.Add(context.WithoutCancel(ctx), Call{Run: n.id, Caller: n.caller, Tool: it.Name, Arguments: Digest([]byte(it.Arguments)), Decision: decision}); err != nil {
		return errors.New("the call can't be recorded now, so it wasn't made")
	}
	return nil
}

var errAfterNo = errors.New("the person has said no already, or didn't answer, so this was NOT done either. Tell the person that nothing was changed")

// askFirst asks the person, and writes down a no.
func (n *run) askFirst(ctx context.Context, it item, q Question) error {
	q.Run, q.Caller, q.Program = n.id, n.caller, n.Program
	n.clock.pause()
	err := errNobody
	if n.Desk != nil {
		err = n.Desk.Ask(ctx, q, n.out.still)
	}
	n.clock.run()
	if err != nil {
		n.refused = true
		return errors.Join(err, n.write(ctx, it, "refused: "+err.Error()))
	}
	return nil
}

// outside makes a call of a tool of a program that the person added. They say
// yes to each one, unless they allowed this tool without asking.
func (n *run) outside(ctx context.Context, it item, t *serverTool) (string, error) {
	arguments := json.RawMessage(strings.TrimSpace(it.Arguments))
	if len(arguments) == 0 {
		arguments = json.RawMessage("{}")
	}
	it.Name = t.label + "/" + t.Name // for the record
	var object map[string]json.RawMessage
	if json.Unmarshal(arguments, &object) != nil || object == nil {
		return "", errors.Join(errors.New("the arguments aren't right: they have to be a JSON object"), n.write(ctx, it, "refused: it isn't possible"))
	}
	asks, x, err := n.Servers.asks(ctx, t)
	if err != nil {
		return "", errors.Join(err, n.write(ctx, it, "refused: "+err.Error()))
	}
	decision := "allowed"
	if asks {
		if n.refused {
			return "", errors.Join(errAfterNo, n.write(ctx, it, "refused: after an earlier no"))
		}
		use := &Use{Server: t.label, Tool: t.Name, Title: t.Title, Description: t.Description, Arguments: indented(arguments)}
		if err := n.askFirst(ctx, it, Question{Tool: it.Name, Kind: "tool", Use: use}); err != nil {
			return "", err
		}
		// The person took their time: is all of it still as it was?
		if _, x, err = n.Servers.asks(ctx, t); err != nil {
			return "", errors.Join(err, n.write(ctx, it, "approved, but not possible any more"))
		}
		decision = "approved"
	}
	if err := n.write(ctx, it, decision); err != nil {
		return "", err
	}
	return n.Servers.call(ctx, t, x, arguments)
}

// change makes a call that changes something, after the person has said yes to
// just this change. The record says what they answered.
func (n *run) change(ctx context.Context, it item, t Tool, folders []Folder) (string, error) {
	c, err := t.prepare(folders, json.RawMessage(it.Arguments))
	switch {
	case err != nil:
		// The reason can have names in it, which the record doesn't keep.
		return "", errors.Join(err, n.write(ctx, it, "refused: it isn't possible"))
	case c.nothing():
		return "The file has this text already.", n.write(ctx, it, "nothing to change")
	case n.refused:
		return "", errors.Join(errAfterNo, n.write(ctx, it, "refused: after an earlier no"))
	}
	if err := n.askFirst(ctx, it, Question{Tool: t.Name, Kind: "file", Change: *c}); err != nil {
		return "", err
	}
	// The person took their time. Everything has to be as it was then.
	if folders, err = n.folders(ctx); err == nil {
		var now *Change
		if now, err = t.prepare(folders, json.RawMessage(it.Arguments)); err == nil && !now.same(c) {
			err = errChanged
		}
	}
	if err != nil {
		return "", errors.Join(err, n.write(ctx, it, "approved, but not possible any more"))
	}
	if err := n.write(ctx, it, "approved"); err != nil {
		return "", err
	}
	return c.do()
}

// ask sends one step to the engine, and its events to the caller. The first
// one has the lists of tools; the others have none.
func (n *run) ask(ctx context.Context, engine Engine, body []byte, lists []json.RawMessage) (*answer, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, engine.Base+"/v1/responses", bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	if engine.Key != "" {
		req.Header.Set("Authorization", "Bearer "+engine.Key)
	}
	client := n.Client
	if client == nil {
		client = http.DefaultClient
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("the engine doesn't answer: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
		return nil, &refusal{resp.StatusCode, b}
	}
	if lists != nil {
		begun := map[string]any{"id": "resp_" + n.id, "object": "response", "created_at": n.started.Unix(), "status": "in_progress", "output": []any{}}
		n.out.send("response.created", map[string]any{"response": begun})
		n.out.send("response.in_progress", map[string]any{"response": begun})
		for _, list := range lists {
			at := len(n.output)
			n.output = append(n.output, list)
			n.out.send("response.output_item.added", map[string]any{"output_index": at, "item": list})
			n.out.send("response.output_item.done", map[string]any{"output_index": at, "item": list})
		}
	}
	lines := bufio.NewScanner(resp.Body)
	lines.Buffer(make([]byte, 64<<10), maxEvent)
	mine := map[int]bool{} // which items of this step are calls of the built-in tools
	for lines.Scan() {
		if strings.HasPrefix(lines.Text(), ":") {
			// The engine is still reading. The caller hears it too, or it would take
			// the silence for the end.
			n.out.sign("the model is reading")
			continue
		}
		data, ok := strings.CutPrefix(lines.Text(), "data:")
		if !ok {
			continue
		}
		if data = strings.TrimSpace(data); data == "[DONE]" {
			break
		}
		var e struct {
			Type     string          `json:"type"`
			Index    *int            `json:"output_index"`
			Item     json.RawMessage `json:"item"`
			Response *answer         `json:"response"`
			Error    json.RawMessage `json:"error"`
		}
		if err := json.Unmarshal([]byte(data), &e); err != nil {
			return nil, errors.New("the engine's answer can't be read")
		}
		switch {
		case e.Error != nil || e.Type == "error":
			return nil, errors.New("the engine stopped with an error")
		case slices.Contains([]string{"response.completed", "response.incomplete", "response.failed"}, e.Type) && e.Response != nil:
			return e.Response, nil
		case e.Index != nil:
			n.pass([]byte(data), e.Type, *e.Index, e.Item, mine)
		}
	}
	if err := lines.Err(); err != nil {
		return nil, fmt.Errorf("the engine stopped in the middle: %w", err)
	}
	return nil, errors.New("the engine stopped in the middle")
}

// pass sends an event of a step to the caller, with the place that its item
// has in the whole answer. A call of a built-in tool becomes an mcp_call.
func (n *run) pass(data []byte, kind string, index int, raw json.RawMessage, mine map[int]bool) {
	if !n.out.on {
		return
	}
	at := len(n.output) + index
	var it item
	_ = json.Unmarshal(raw, &it)
	if kind == "response.output_item.added" && it.Type == "function_call" && n.isMine(it.Name) {
		mine[index] = true
		it.Arguments = ""
		n.out.send(kind, map[string]any{"output_index": at, "item": n.call(it, "in_progress", "", nil)})
		return
	}
	if mine[index] {
		if kind == "response.output_item.done" { // the model has asked; now it is done
			id := "mcp_" + it.CallID
			n.out.send("response.mcp_call_arguments.done", map[string]any{"item_id": id, "output_index": at, "arguments": it.Arguments})
			n.out.send("response.mcp_call.in_progress", map[string]any{"item_id": id, "output_index": at})
		}
		return
	}
	var fields map[string]any
	if json.Unmarshal(data, &fields) == nil {
		fields["output_index"] = at
		n.out.send(kind, fields)
	}
}

// fail ends the run with an error of its own.
func (n *run) fail(why string) {
	n.end("failed", "", must(map[string]string{"code": "server_error", "message": why}))
}

func (n *run) end(status, why string, failure json.RawMessage) {
	n.ended = true
	for _, i := range n.open {
		n.out.send("response.output_item.done", map[string]any{"output_index": i, "item": n.output[i]})
	}
	if n.output == nil {
		n.output = []json.RawMessage{}
	}
	r := map[string]any{"id": "resp_" + n.id, "object": "response", "created_at": n.started.Unix(), "completed_at": time.Now().Unix(),
		"status": status, "model": n.model, "output": n.output, "usage": n.usage, "error": nil, "incomplete_details": nil}
	if why != "" {
		r["incomplete_details"] = reason{why}
	}
	if failure != nil {
		r["error"] = failure
	}
	if n.out.on {
		n.out.send("response."+status, map[string]any{"response": r})
		return
	}
	n.out.w.Header().Set("Content-Type", "application/json")
	_, _ = n.out.w.Write(must(r))
}

// refusal is an answer of the engine that isn't 200.
type refusal struct {
	code int
	body []byte
}

func (r *refusal) Error() string { return fmt.Sprintf("the engine answered %d", r.code) }

func (r *refusal) write(w http.ResponseWriter) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(r.code)
	_, _ = w.Write(r.body)
}

// events writes the stream to the caller; not when they didn't ask for one.
type events struct {
	w     http.ResponseWriter
	on    bool
	begun bool
	n     int
}

func (e *events) still() { e.sign("waiting for the person") }

// sign is a line that means nothing, so the caller sees that the run goes on.
func (e *events) sign(why string) {
	if !e.begun {
		return
	}
	fmt.Fprintf(e.w, ": %s\n\n", why)
	if f, ok := e.w.(http.Flusher); ok {
		f.Flush()
	}
}

func (e *events) send(kind string, fields map[string]any) {
	if !e.on {
		return
	}
	if !e.begun {
		e.w.Header().Set("Content-Type", "text/event-stream")
		e.w.Header().Set("Cache-Control", "no-cache")
		e.begun = true
	}
	fields["type"], fields["sequence_number"] = kind, e.n
	e.n++
	fmt.Fprintf(e.w, "event: %s\ndata: %s\n\n", kind, must(fields))
	if f, ok := e.w.(http.Flusher); ok {
		f.Flush()
	}
}
