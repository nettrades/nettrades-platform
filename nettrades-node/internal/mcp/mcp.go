// =============================================================================
// FILE: nettrades-node/internal/mcp/mcp.go
// PURPOSE:
//
//	Talks to one MCP server on this computer (#646, ADR-044 decision 4): a
//	program with tools, which is started here and spoken to over its standard
//	input and output. Only its tools are used.
//
//	- The protocol of 2026-07-28 is asked for first. A server that doesn't
//	  know it gets the handshake of the versions before.
//	- Every request has a time limit, and a request that is given up is
//	  cancelled at the server. A server that hangs, stops or writes rubbish
//	  gives an error here and nothing worse.
//	- The server gets the environment that it is given, and not the NODE's.
//	- What a server says is limited in size. It isn't trusted anywhere.
//
//	Who may start one, and with whose permission a tool runs, is decided in
//	internal/agent.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package mcp

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os/exec"
	"slices"
	"strings"
	"sync"
	"time"
)

const (
	// Version is the protocol that is asked for first.
	Version = "2026-07-28"

	maxLine  = 4 << 20 // bytes of one message
	maxTools = 200
	maxPages = 50
	keepSaid = 4 << 10 // bytes of the last errors that are kept
)

// handshakes are the older versions, the newest first.
var handshakes = []string{"2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"}

// Command is the program to start. Nothing goes through a shell.
type Command struct {
	Path string
	Args []string
	Env  []string // all of it
	Dir  string
	// Name and NodeVersion are what the server is told about its caller.
	Name, NodeVersion string
}

// Times are the limits. The zero value has the usual ones.
type Times struct {
	Probe time.Duration // until the older handshake is tried too
	Start time.Duration // until it has answered at all; the first start can be a download
	End   time.Duration // for each step of stopping
}

func (t Times) usual() Times {
	or := func(d *time.Duration, usual time.Duration) {
		if *d == 0 {
			*d = usual
		}
	}
	or(&t.Probe, 3*time.Second)
	or(&t.Start, 90*time.Second)
	or(&t.End, 3*time.Second)
	return t
}

// Tool is a tool of a server, in its own words.
type Tool struct {
	Name        string          `json:"name"`
	Title       string          `json:"title,omitempty"`
	Description string          `json:"description,omitempty"`
	InputSchema json.RawMessage `json:"inputSchema"`
	Annotations struct {
		// ReadOnly and OpenWorld are what the server says of itself.
		ReadOnly  bool  `json:"readOnlyHint,omitempty"`
		OpenWorld *bool `json:"openWorldHint,omitempty"`
	} `json:"annotations"`
}

// Failed is a program that didn't come up, with the end of its error output.
type Failed struct {
	Why  error
	Said string
}

func (f *Failed) Error() string { return f.Why.Error() }
func (f *Failed) Unwrap() error { return f.Why }

// ErrGone: the server has stopped.
var ErrGone = errors.New("the program has stopped")

// Error is an answer of the server that says no.
type Error struct {
	Code    int             `json:"code"`
	Message string          `json:"message"`
	Data    json.RawMessage `json:"data,omitempty"`
}

func (e *Error) Error() string { return fmt.Sprintf("the program answered: %s", short(e.Message)) }

const errUnsupported = -32022 // of 2026-07-28: another version is wanted

// Client is a running server.
type Client struct {
	cmd     *exec.Cmd
	in      io.WriteCloser
	out     io.Closer
	child   child
	about   map[string]string
	times   Times
	version string

	writing sync.Mutex
	mu      sync.Mutex
	next    int
	waiting map[int]chan answer
	said    []byte // the end of its standard error
	gone    chan struct{}
	ended   chan struct{} // the process has been reaped
	once    sync.Once
}

type answer struct {
	Result json.RawMessage `json:"result"`
	Error  *Error          `json:"error"`
}

// Start starts the program, and returns when it has said that it can speak.
func Start(ctx context.Context, c Command, times Times) (*Client, error) {
	cmd := exec.Command(c.Path, c.Args...)
	cmd.Env, cmd.Dir = c.Env, c.Dir
	if cmd.Env == nil {
		cmd.Env = []string{}
	}
	configure(cmd)
	in, err := cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	out, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	n := &Client{cmd: cmd, in: in, out: out, times: times.usual(), waiting: map[int]chan answer{}, gone: make(chan struct{}), ended: make(chan struct{}),
		about: map[string]string{"name": c.Name, "version": c.NodeVersion}}
	cmd.Stderr = (*errorsOf)(n)
	cmd.WaitDelay = n.times.End
	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("the program can't be started: %w", err)
	}
	n.child = began(cmd)
	go n.read(out)
	starting, done := context.WithTimeout(ctx, n.times.Start)
	defer done()
	if err := n.greet(starting); err != nil {
		n.Close()
		if ctx.Err() == nil && errors.Is(err, context.DeadlineExceeded) {
			err = fmt.Errorf("the program didn't answer within %s; is it an MCP server?", n.times.Start)
		}
		return nil, &Failed{err, n.Said()}
	}
	return n, nil
}

// greet finds the protocol that both know. A server of before 2026-07-28 says
// anything at all to the first question, or nothing; then it gets the older
// handshake. A slow one can still answer the first question after that.
func (n *Client) greet(ctx context.Context) error {
	ctx, done := context.WithCancel(ctx)
	defer done()
	type reply struct {
		result json.RawMessage
		err    error
	}
	ask := func(method string, params map[string]any) chan reply {
		out := make(chan reply, 1)
		go func() {
			r, err := n.request(ctx, method, params)
			out <- reply{r, err}
		}()
		return out
	}
	discover := ask("server/discover", n.withMeta(nil))
	probe := time.NewTimer(n.times.Probe)
	defer probe.Stop()
	var older chan reply
	handshake := func() {
		if older == nil {
			older = ask("initialize", map[string]any{"protocolVersion": handshakes[0], "capabilities": map[string]any{}, "clientInfo": n.about})
		}
	}
	for {
		select {
		case r := <-discover:
			var no *Error
			switch {
			case r.err == nil:
				var d struct {
					Versions []string `json:"supportedVersions"`
				}
				if json.Unmarshal(r.result, &d) == nil && slices.Contains(d.Versions, Version) {
					n.version = Version
					return nil
				}
				return fmt.Errorf("the program speaks other versions of the protocol than %s: %s", Version, short(strings.Join(d.Versions, ", ")))
			case errors.As(r.err, &no) && no.Code == errUnsupported:
				return fmt.Errorf("the program doesn't know the version %s of the protocol", Version)
			case !errors.As(r.err, &no):
				return r.err
			}
			discover = nil
			handshake()
		case <-probe.C:
			handshake()
		case r := <-older:
			if r.err != nil {
				var no *Error
				if errors.As(r.err, &no) && discover != nil {
					older = nil // a slow one of 2026-07-28, which doesn't know the handshake
					probe.Reset(n.times.Start)
					continue
				}
				return r.err
			}
			var i struct {
				Version string `json:"protocolVersion"`
			}
			if json.Unmarshal(r.result, &i) != nil || !slices.Contains(handshakes, i.Version) {
				return fmt.Errorf("the program wants a version of the protocol that isn't known here: %s", short(i.Version))
			}
			n.version = i.Version
			return n.send(map[string]any{"jsonrpc": "2.0", "method": "notifications/initialized"})
		}
	}
}

// Speaks is the version of the protocol that is used.
func (n *Client) Speaks() string { return n.version }

// Gone is closed when the server has stopped.
func (n *Client) Gone() <-chan struct{} { return n.gone }

// Said is the end of what it wrote to its standard error: for the person who
// looks for a reason, and never for a model.
func (n *Client) Said() string {
	n.mu.Lock()
	defer n.mu.Unlock()
	return strings.ToValidUTF8(string(n.said), "")
}

// Tools asks for all tools.
func (n *Client) Tools(ctx context.Context) ([]Tool, error) {
	var all []Tool
	var cursor *string
	for range maxPages {
		params := map[string]any{}
		if cursor != nil {
			params["cursor"] = *cursor
		}
		raw, err := n.ask(ctx, "tools/list", params)
		if err != nil {
			return nil, err
		}
		var page struct {
			Tools []Tool  `json:"tools"`
			Next  *string `json:"nextCursor"`
		}
		if err := json.Unmarshal(raw, &page); err != nil {
			return nil, errors.New("the list of tools can't be read")
		}
		for _, t := range page.Tools {
			var schema map[string]any
			if t.Name == "" || len(t.Name) > 128 || json.Unmarshal(t.InputSchema, &schema) != nil || schema == nil {
				return nil, fmt.Errorf("the tool %q isn't described as it has to be", short(t.Name))
			}
			if slices.ContainsFunc(all, func(o Tool) bool { return o.Name == t.Name }) {
				return nil, fmt.Errorf("there are two tools with the name %q", short(t.Name))
			}
			all = append(all, t)
		}
		if len(all) > maxTools {
			return nil, fmt.Errorf("the program has more than %d tools", maxTools)
		}
		if page.Next == nil {
			return all, nil
		}
		cursor = page.Next
	}
	return nil, errors.New("the list of tools has no end")
}

// Call uses a tool. failed: the tool says that it didn't work, and text why.
func (n *Client) Call(ctx context.Context, tool string, arguments json.RawMessage) (text string, failed bool, err error) {
	raw, err := n.ask(ctx, "tools/call", map[string]any{"name": tool, "arguments": arguments})
	if err != nil {
		return "", false, err
	}
	var r struct {
		Kind       string            `json:"resultType"`
		Content    []json.RawMessage `json:"content"`
		Structured json.RawMessage   `json:"structuredContent"`
		Failed     bool              `json:"isError"`
	}
	if err := json.Unmarshal(raw, &r); err != nil {
		return "", false, errors.New("the answer of the tool can't be read")
	}
	switch r.Kind {
	case "", "complete":
	case "input_required":
		return "", false, errors.New("the tool wants to ask the person something, which isn't possible here")
	default:
		return "", false, errors.New("the answer of the tool can't be read")
	}
	var parts []string
	for _, c := range r.Content {
		parts = append(parts, inWords(c))
	}
	if len(parts) == 0 && len(r.Structured) > 0 && string(r.Structured) != "null" {
		parts = append(parts, string(r.Structured))
	}
	return strings.Join(parts, "\n"), r.Failed, nil
}

// inWords is one part of an answer as text.
func inWords(raw json.RawMessage) string {
	var c struct {
		Type     string `json:"type"`
		Text     string `json:"text"`
		Name     string `json:"name"`
		URI      string `json:"uri"`
		Resource struct {
			URI  string  `json:"uri"`
			Text *string `json:"text"`
		} `json:"resource"`
	}
	if json.Unmarshal(raw, &c) != nil {
		return "[something that can't be read]"
	}
	switch {
	case c.Type == "text":
		return c.Text
	case c.Type == "resource" && c.Resource.Text != nil:
		return *c.Resource.Text
	case c.Type == "resource":
		return fmt.Sprintf("[a file that isn't text: %s]", c.Resource.URI)
	case c.Type == "resource_link":
		return fmt.Sprintf("[%s: %s]", c.Name, c.URI)
	}
	return fmt.Sprintf("[%s: only text can be read here]", c.Type)
}

func (n *Client) withMeta(params map[string]any) map[string]any {
	if params == nil {
		params = map[string]any{}
	}
	params["_meta"] = map[string]any{
		"io.modelcontextprotocol/protocolVersion":    Version,
		"io.modelcontextprotocol/clientInfo":         n.about,
		"io.modelcontextprotocol/clientCapabilities": map[string]any{},
	}
	return params
}

// ask is a request in the version that was agreed on.
func (n *Client) ask(ctx context.Context, method string, params map[string]any) (json.RawMessage, error) {
	if n.version == Version {
		params = n.withMeta(params)
	}
	return n.request(ctx, method, params)
}

func (n *Client) request(ctx context.Context, method string, params map[string]any) (json.RawMessage, error) {
	got := make(chan answer, 1)
	n.mu.Lock()
	n.next++
	id := n.next
	n.waiting[id] = got
	n.mu.Unlock()
	defer func() {
		n.mu.Lock()
		delete(n.waiting, id)
		n.mu.Unlock()
	}()
	// A server that doesn't read blocks the writing, and nobody else.
	sent := make(chan error, 1)
	go func() {
		sent <- n.send(map[string]any{"jsonrpc": "2.0", "id": id, "method": method, "params": params})
	}()
	for {
		select {
		case err := <-sent:
			if err != nil {
				return nil, ErrGone
			}
			sent = nil
		case a := <-got:
			if a.Error != nil {
				return nil, a.Error
			}
			return a.Result, nil
		case <-n.gone:
			return nil, ErrGone
		case <-ctx.Done():
			if method != "initialize" { // that one can't be cancelled
				go func() {
					_ = n.send(map[string]any{"jsonrpc": "2.0", "method": "notifications/cancelled", "params": map[string]any{"requestId": id, "reason": "given up"}})
				}()
			}
			return nil, ctx.Err()
		}
	}
}

func (n *Client) send(message any) error {
	b, err := json.Marshal(message)
	if err != nil {
		return err
	}
	n.writing.Lock()
	defer n.writing.Unlock()
	_, err = n.in.Write(append(b, '\n'))
	return err
}

// read takes what the server writes, until it stops.
func (n *Client) read(out io.Reader) {
	lines := bufio.NewScanner(out)
	lines.Buffer(make([]byte, 64<<10), maxLine)
	for lines.Scan() {
		line := bytes.TrimSpace(lines.Bytes())
		var m struct {
			answer
			ID     json.RawMessage `json:"id"`
			Method string          `json:"method"`
		}
		if len(line) == 0 || line[0] != '{' || json.Unmarshal(line, &m) != nil {
			continue // not a message: some programs greet people here
		}
		if m.Method != "" {
			if len(m.ID) > 0 {
				go n.decline(slices.Clone(m.ID), m.Method)
			}
			continue
		}
		var id int
		if json.Unmarshal(m.ID, &id) != nil {
			continue
		}
		n.mu.Lock()
		got := n.waiting[id]
		delete(n.waiting, id)
		n.mu.Unlock()
		if got != nil {
			got <- answer{Result: slices.Clone(m.Result), Error: m.Error}
		}
	}
	close(n.gone)
	n.child.kill() // a message that is too long also ends here
	_ = n.cmd.Wait()
	n.child.release()
	close(n.ended)
}

// decline answers what a server of an older version may ask. It gets nothing.
func (n *Client) decline(id json.RawMessage, method string) {
	reply := map[string]any{"jsonrpc": "2.0", "id": id}
	if method == "ping" {
		reply["result"] = map[string]any{}
	} else {
		reply["error"] = map[string]any{"code": -32601, "message": "not available here"}
	}
	_ = n.send(reply)
}

// Close stops the server: it is told, then asked, then made to.
func (n *Client) Close() {
	n.once.Do(func() {
		go n.in.Close() // it waits for a write that hangs
		if !n.within(n.times.End) {
			n.child.ask()
			if !n.within(n.times.End) {
				n.child.kill()
				if !n.within(n.times.End) {
					_ = n.out.Close() // something that it left behind still holds it
				}
			}
		}
	})
	<-n.ended
}

func (n *Client) within(d time.Duration) bool {
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-n.ended:
		return true
	case <-t.C:
		return false
	}
}

// errorsOf keeps the end of what the server writes to its standard error.
type errorsOf Client

func (e *errorsOf) Write(b []byte) (int, error) {
	e.mu.Lock()
	defer e.mu.Unlock()
	e.said = append(e.said, b...)
	if len(e.said) > keepSaid {
		e.said = slices.Clone(e.said[len(e.said)-keepSaid:])
	}
	return len(b), nil
}

func short(s string) string {
	s = strings.ToValidUTF8(s, "")
	if r := []rune(s); len(r) > 200 {
		return string(r[:200]) + "…"
	}
	return s
}
