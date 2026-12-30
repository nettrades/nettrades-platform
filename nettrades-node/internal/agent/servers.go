// =============================================================================
// FILE: nettrades-node/internal/agent/servers.go
// PURPOSE:
//
//	The programs with tools (MCP servers) that the person added for the
//	assistant (#646, ADR-044 decision 4, ADR-050 decision 2).
//
//	- Nothing starts before the person approved the program: the file, its
//	  digest and its arguments (program.go). Then they approve its tools, as
//	  the program describes them. A tool whose description, parameters or
//	  own words about itself change can't be used until they approve it again.
//	- Each tool is off, asks before each call, or may be used without asking.
//	  The last is possible only for a tool that says that it only reads and
//	  reaches nothing outside this computer.
//	- The organisation of an enrolled NODE decides which programs there may
//	  be. The rule is asked for before each start and each call.
//	- A program is started when it is needed, and stopped when it wasn't for
//	  ten minutes. One that hangs or stops gives an error to the model.
//	- The values of its settings are encrypted, and are never given out again.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package agent

import (
	"bytes"
	"cmp"
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/mcp"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/store"
)

const (
	// MaxServers that a person can add.
	MaxServers  = 20
	idleFor     = 10 * time.Minute
	callTime    = 2 * time.Minute  // for one call of a tool
	quietAfter  = 30 * time.Second // after a start that failed: the same answer
	maxDescribe = 2000             // characters of a description that the model gets
)

// How a tool may be used.
const (
	ToolOff    = "off"
	ToolAsk    = "ask"
	ToolAlways = "always"
)

// The states of a server.
const (
	StateOff       = "off"
	StateForbidden = "forbidden" // by the organisation, or on this kind of NODE
	StateProgram   = "program"   // the program waits for the person's approval
	StateTools     = "tools"     // its tools do
	StateReady     = "ready"
	StateBroken    = "broken" // Why says it
)

var serverName = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]{0,31}$`)

// ErrNoServer: there is no server with this name.
var ErrNoServer = errors.New("there is no program with this name")

// ErrShown: what the person approves isn't what there is now.
var ErrShown = errors.New("this isn't what was shown any more; look at it again")

// Vault encrypts a text for a place, and gives it back.
type Vault interface {
	Seal(ctx context.Context, text []byte, place string) ([]byte, error)
	Open(ctx context.Context, sealed []byte, place string) ([]byte, error)
}

// ServerTool is a tool as the person sees it.
type ServerTool struct {
	Name        string          `json:"name"`
	Title       string          `json:"title,omitempty"`
	Description string          `json:"description"`
	Parameters  json.RawMessage `json:"parameters"`
	Digest      string          `json:"digest"`
	// Use is off, ask or always; empty: not approved yet.
	Use string `json:"use"`
	// Reads: it says that it only reads, on this computer. Then Use can be
	// always.
	Reads bool `json:"reads"`
	// Changed: a tool with this name was approved, and was another one.
	Changed bool `json:"changed,omitempty"`
}

// Server is a program as the person sees it.
type Server struct {
	Name      string       `json:"name"`
	Command   string       `json:"command"`
	Args      []string     `json:"args"`
	Settings  []string     `json:"settings"` // the names, never the values
	Program   string       `json:"program"`  // the file that is started
	Elsewhere []string     `json:"elsewhere,omitempty"`
	On        bool         `json:"on"`
	State     string       `json:"state"`
	Why       string       `json:"why,omitempty"`
	Said      string       `json:"said,omitempty"` // the end of its error output
	Running   bool         `json:"running"`
	Digest    string       `json:"digest,omitempty"` // what an approval has to name
	Tools     []ServerTool `json:"tools"`
}

// row is a server in the database.
type row struct {
	Name, Command string
	Args          []string
	Env           []byte
	EnvNames      []string
	On            bool
	Program       string
	Tools         []ServerTool
}

// Servers has them all, and those that run.
type Servers struct {
	DB    *store.DB
	Vault Vault
	// Allowed says why a program can't be used here; nil: it can.
	Allowed func(command string, args []string) error
	Version string
	Dir     string // where they are started
	Times   mcp.Times

	files digests
	mu    sync.Mutex
	live  map[string]*live
	ended bool
}

// live is what is known of a server since the NODE started.
type live struct {
	starting sync.Mutex // one start at a time
	client   *mcp.Client
	program  string // the digest that it was started with
	tools    []ServerTool
	listed   bool
	failed   error
	failedAt time.Time
	said     string
	calls    int
	used     time.Time
}

func (s *Servers) of(name string) *live {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.live == nil {
		s.live = map[string]*live{}
	}
	if s.live[name] == nil {
		s.live[name] = &live{}
	}
	return s.live[name]
}

const columns = "name, command, args, env, env_names, enabled, program, tools"

func scan(r interface{ Scan(...any) error }) (row, error) {
	var x row
	var args, names, tools string
	if err := r.Scan(&x.Name, &x.Command, &args, &x.Env, &names, &x.On, &x.Program, &tools); err != nil {
		return x, err
	}
	err := errors.Join(json.Unmarshal([]byte(args), &x.Args), json.Unmarshal([]byte(names), &x.EnvNames))
	if tools != "" {
		err = errors.Join(err, json.Unmarshal([]byte(tools), &x.Tools))
	}
	return x, err
}

func (s *Servers) row(ctx context.Context, name string) (row, error) {
	x, err := scan(s.DB.QueryRowContext(ctx, "SELECT "+columns+" FROM agent_server WHERE name = ?", name))
	if errors.Is(err, sql.ErrNoRows) {
		return x, ErrNoServer
	}
	return x, err
}

// Names are those that can be asked for: they are on.
func (s *Servers) Names(ctx context.Context) ([]string, error) {
	all, err := s.rows(ctx)
	var out []string
	for _, x := range all {
		if x.On {
			out = append(out, x.Name)
		}
	}
	return out, err
}

func (s *Servers) rows(ctx context.Context) ([]row, error) {
	rows, err := s.DB.QueryContext(ctx, "SELECT "+columns+" FROM agent_server ORDER BY added_at, name")
	if err != nil {
		return nil, fmt.Errorf("agent: %w", err)
	}
	defer rows.Close()
	var out []row
	for rows.Next() {
		x, err := scan(rows)
		if err != nil {
			return nil, fmt.Errorf("agent: %w", err)
		}
		out = append(out, x)
	}
	return out, rows.Err()
}

// List is every server, as the person sees it. It starts none.
func (s *Servers) List(ctx context.Context) ([]Server, error) {
	all, err := s.rows(ctx)
	if err != nil {
		return nil, err
	}
	out := make([]Server, len(all))
	for i, x := range all {
		out[i] = s.view(x)
	}
	return out, nil
}

// Get is one server.
func (s *Servers) Get(ctx context.Context, name string) (Server, error) {
	x, err := s.row(ctx, name)
	if err != nil {
		return Server{}, err
	}
	return s.view(x), nil
}

func (s *Servers) view(x row) Server {
	v := Server{Name: x.Name, Command: x.Command, Args: x.Args, Settings: x.EnvNames, On: x.On, Tools: x.Tools}
	if v.Tools == nil {
		v.Tools = []ServerTool{}
	}
	l := s.of(x.Name)
	s.mu.Lock()
	client, listed, tools, failed, said := l.client, l.listed, l.tools, l.failed, l.said
	s.mu.Unlock()
	v.Running, v.Said = client != nil && !over(client), said
	p, err := s.files.find(x.Command, x.Args, s.Dir)
	v.Program, v.Elsewhere = p.Path, p.Elsewhere
	forbidden := s.Allowed(x.Command, x.Args)
	switch {
	case forbidden != nil:
		v.State, v.Why = StateForbidden, forbidden.Error()
	case err != nil:
		v.State, v.Why = StateBroken, err.Error()
	case p.Digest != x.Program:
		v.State, v.Digest = StateProgram, p.Digest
		if x.Program != "" {
			v.Why = "the program was changed since you approved it"
		}
	case !x.On:
		v.State = StateOff
	case failed != nil:
		v.State, v.Why = StateBroken, failed.Error()
	default:
		v.State = StateReady
		if listed {
			v.Tools = compare(x.Tools, tools)
		}
		if len(x.Tools) == 0 && !listed || slices.ContainsFunc(v.Tools, func(t ServerTool) bool { return t.Use == "" }) {
			v.State = StateTools
			if listed { // otherwise Check has to look first
				v.Digest = listDigest(tools)
			}
		}
	}
	return v
}

func over(c *mcp.Client) bool {
	select {
	case <-c.Gone():
		return true
	default:
		return false
	}
}

// compare is the list of a server, with what the person approved of it.
func compare(approved, listed []ServerTool) []ServerTool {
	out := make([]ServerTool, len(listed))
	for i, t := range listed {
		t.Use, t.Changed = "", false
		if j := slices.IndexFunc(approved, func(a ServerTool) bool { return a.Name == t.Name }); j >= 0 {
			if approved[j].Digest == t.Digest {
				t.Use = approved[j].Use
			} else {
				t.Changed = true
			}
		}
		out[i] = t
	}
	return out
}

func listDigest(tools []ServerTool) string {
	parts := make([]string, len(tools))
	for i, t := range tools {
		parts[i] = t.Digest
	}
	return Digest(must(parts))
}

// plain writes JSON in one way only. A name that is there twice is there once
// then, so the person and the model get the same one.
func plain(raw json.RawMessage) json.RawMessage {
	var v map[string]any
	read := json.NewDecoder(bytes.NewReader(raw))
	read.UseNumber()
	if read.Decode(&v) != nil || v == nil {
		return json.RawMessage("{}")
	}
	return must(v)
}

func indented(raw json.RawMessage) string {
	var out bytes.Buffer
	if json.Indent(&out, raw, "", "  ") != nil {
		return string(raw)
	}
	return out.String()
}

// described is a tool in the form in which the person approves it.
func described(t mcp.Tool) ServerTool {
	out := ServerTool{Name: t.Name, Title: t.Title, Description: t.Description, Parameters: plain(t.InputSchema),
		Reads: t.Annotations.ReadOnly && t.Annotations.OpenWorld != nil && !*t.Annotations.OpenWorld}
	out.Digest = Digest(must([]any{out.Name, out.Title, out.Description, out.Parameters, out.Reads}))
	return out
}

// Put adds a server, or replaces it. It isn't approved then. A setting with
// the value nil keeps the value that it has.
func (s *Servers) Put(ctx context.Context, name, command string, args []string, env map[string]*string) error {
	if !serverName.MatchString(name) || name == Label || name == DocumentsLabel {
		return fmt.Errorf("%w: a name has small letters, digits, - and _, at most 32, and isn't %q or %q", ErrServer, Label, DocumentsLabel)
	}
	if err := checkCommand(command, args); err != nil {
		return err
	}
	if err := s.Allowed(command, args); err != nil {
		return fmt.Errorf("%w: %w", ErrServer, err)
	}
	if _, err := s.files.find(command, args, s.Dir); err != nil {
		return fmt.Errorf("%w: %w", ErrServer, err)
	}
	old, err := s.row(ctx, name)
	if err != nil && !errors.Is(err, ErrNoServer) {
		return err
	}
	values := map[string]string{}
	names := []string{}
	for k, v := range env {
		if v == nil {
			before, err := s.settings(ctx, old)
			if err != nil {
				return err
			}
			known, ok := before[k]
			if !ok {
				return fmt.Errorf("%w: the setting %s has no value", ErrServer, k)
			}
			v = &known
		}
		if err := checkEnv(k, *v); err != nil {
			return fmt.Errorf("%w: %w", ErrServer, err)
		}
		values[k], names = *v, append(names, k)
	}
	slices.Sort(names)
	var sealed []byte
	if len(values) > 0 {
		if sealed, err = s.Vault.Seal(ctx, must(values), "server/"+name); err != nil {
			return err
		}
	}
	if args == nil {
		args = []string{}
	}
	s.stop(name)
	err = s.DB.Do(ctx, func(tx *sql.Tx) error {
		var n int
		if err := tx.QueryRowContext(ctx, "SELECT count(*) FROM agent_server WHERE name <> ?", name).Scan(&n); err != nil {
			return err
		}
		if n >= MaxServers {
			return fmt.Errorf("%w: there can be %d", ErrServer, MaxServers)
		}
		_, err := tx.ExecContext(ctx, `INSERT INTO agent_server (name, command, args, env, env_names, added_at) VALUES (?, ?, ?, ?, ?, ?)
			ON CONFLICT (name) DO UPDATE SET command = excluded.command, args = excluded.args, env = excluded.env, env_names = excluded.env_names,
			program = '', tools = '', enabled = 1`, name, command, string(must(args)), sealed, string(must(names)), time.Now().UnixMilli())
		return err
	})
	s.stop(name) // one that began with the old text in between
	return err
}

func (s *Servers) settings(ctx context.Context, x row) (map[string]string, error) {
	out := map[string]string{}
	if len(x.Env) == 0 {
		return out, nil
	}
	text, err := s.Vault.Open(ctx, x.Env, "server/"+x.Name)
	if err != nil {
		return nil, fmt.Errorf("the settings of %q can't be read; give them again", x.Name)
	}
	return out, json.Unmarshal(text, &out)
}

// Remove takes a server away.
func (s *Servers) Remove(ctx context.Context, name string) error {
	err := s.change(ctx, name, "DELETE FROM agent_server WHERE name = ?", name)
	s.stop(name)
	return err
}

// Switch turns a server on or off.
func (s *Servers) Switch(ctx context.Context, name string, on bool) error {
	err := s.change(ctx, name, "UPDATE agent_server SET enabled = ? WHERE name = ?", on, name)
	if !on {
		s.stop(name)
	}
	return err
}

func (s *Servers) change(ctx context.Context, name, statement string, args ...any) error {
	return s.DB.Do(ctx, func(tx *sql.Tx) error {
		r, err := tx.ExecContext(ctx, statement, args...)
		if err != nil {
			return err
		}
		if n, err := r.RowsAffected(); err != nil || n == 0 {
			return cmp.Or(err, ErrNoServer)
		}
		return nil
	})
}

// Use says how approved tools may be used.
func (s *Servers) Use(ctx context.Context, name string, how map[string]string) error {
	x, err := s.row(ctx, name)
	if err != nil {
		return err
	}
	before := string(must(x.Tools))
	for tool, use := range how {
		i := slices.IndexFunc(x.Tools, func(t ServerTool) bool { return t.Name == tool })
		switch {
		case i < 0:
			return fmt.Errorf("%w: %q has no approved tool %q", ErrServer, name, tool)
		case use != ToolOff && use != ToolAsk && use != ToolAlways:
			return fmt.Errorf("%w: a tool is off, ask or always", ErrServer)
		case use == ToolAlways && !x.Tools[i].Reads:
			return fmt.Errorf("%w: %q can change something or reach the internet, so it asks each time", ErrServer, tool)
		}
		x.Tools[i].Use = use
	}
	return s.change(ctx, name, "UPDATE agent_server SET tools = ? WHERE name = ? AND tools = ?", string(must(x.Tools)), name, before)
}

// Approve approves what digest names: the program, which is then started to
// see its tools, or the tools.
func (s *Servers) Approve(ctx context.Context, name, digest string) error {
	v, err := s.Get(ctx, name)
	if err != nil {
		return err
	}
	if v.Digest == "" || v.Digest != digest {
		return ErrShown
	}
	if v.State == StateProgram {
		if err := s.change(ctx, name, "UPDATE agent_server SET program = ? WHERE name = ?", digest, name); err != nil {
			return err
		}
		s.stop(name)
		return s.Check(ctx, name)
	}
	for i := range v.Tools {
		if v.Tools[i].Use == "" {
			v.Tools[i].Use = ToolAsk
		}
		v.Tools[i].Changed = false
	}
	return s.change(ctx, name, "UPDATE agent_server SET tools = ? WHERE name = ?", string(must(v.Tools)), name)
}

// Check starts a server, so its state says what is wrong with it. That it
// doesn't work is no error here.
func (s *Servers) Check(ctx context.Context, name string) error {
	x, err := s.row(ctx, name)
	if err != nil {
		return err
	}
	l := s.of(name)
	s.mu.Lock()
	l.failed = nil
	s.mu.Unlock()
	if x.On {
		_, _ = s.start(ctx, x)
	}
	return nil
}

// may says why a server can't be used now.
func (s *Servers) may(x row) (program, error) {
	if err := s.Allowed(x.Command, x.Args); err != nil {
		return program{}, err
	}
	if !x.On {
		return program{}, errors.New("it is turned off")
	}
	p, err := s.files.find(x.Command, x.Args, s.Dir)
	if err == nil && p.Digest != x.Program {
		err = errors.New("the person hasn't approved this program")
	}
	return p, err
}

// start gives the running server. It starts it when it doesn't run.
func (s *Servers) start(ctx context.Context, x row) (*live, error) {
	p, err := s.may(x)
	if err != nil {
		return nil, err
	}
	l := s.of(x.Name)
	l.starting.Lock()
	defer l.starting.Unlock()
	s.mu.Lock()
	client, failed, at := l.client, l.failed, l.failedAt
	s.mu.Unlock()
	switch {
	case client != nil && !over(client) && l.program == p.Digest:
		return l, nil
	case failed != nil && time.Since(at) < quietAfter:
		return nil, failed
	case client != nil:
		client.Close()
	}
	env, err := s.settings(ctx, x)
	var tools []mcp.Tool
	client = nil
	if err == nil {
		client, err = mcp.Start(ctx, mcp.Command{Path: p.Path, Args: x.Args, Env: environment(env, p.Path), Dir: s.Dir, Name: "NETTRADES", NodeVersion: s.Version}, s.Times)
	}
	if err == nil {
		listing, done := context.WithTimeout(ctx, callTime)
		tools, err = client.Tools(listing)
		done()
	}
	said := ""
	var wrong *mcp.Failed
	if client != nil {
		said = client.Said()
	} else if errors.As(err, &wrong) {
		said = wrong.Said
	}
	if err != nil && client != nil {
		client.Close()
		client = nil
	}
	s.mu.Lock()
	l.client, l.said, l.program, l.used = client, said, p.Digest, time.Now()
	l.failed, l.failedAt = nil, time.Time{}
	if err != nil && ctx.Err() == nil {
		l.failed, l.failedAt = err, time.Now()
	}
	if err == nil {
		l.tools, l.listed = make([]ServerTool, len(tools)), true
		for i, t := range tools {
			l.tools[i] = described(t)
		}
	}
	late := s.ended || s.live[x.Name] != l // the NODE stops, or it was taken away meanwhile
	s.mu.Unlock()
	if late && client != nil {
		client.Close()
		return nil, mcp.ErrGone
	}
	return l, err
}

// stop stops a server and forgets what was known of it.
func (s *Servers) stop(name string) {
	s.mu.Lock()
	l := s.live[name]
	delete(s.live, name)
	var client *mcp.Client
	if l != nil {
		client = l.client
	}
	s.mu.Unlock()
	if client != nil {
		client.Close()
	}
}

// Tidy stops the servers that weren't used for a time, and those that may not
// run any more. It returns when ctx ends, with none left.
func (s *Servers) Tidy(ctx context.Context) {
	tick := time.NewTicker(time.Minute)
	defer tick.Stop()
	for {
		select {
		case <-tick.C:
			s.tidy(ctx, idleFor)
		case <-ctx.Done():
			s.mu.Lock()
			s.ended = true
			var all []string
			for name := range s.live {
				all = append(all, name)
			}
			s.mu.Unlock()
			var group sync.WaitGroup
			for _, name := range all {
				group.Go(func() { s.stop(name) })
			}
			group.Wait()
			return
		}
	}
}

func (s *Servers) tidy(ctx context.Context, idle time.Duration) {
	all, err := s.rows(ctx)
	if err != nil {
		return
	}
	for _, x := range all {
		_, forbidden := s.may(x)
		s.mu.Lock()
		l := s.live[x.Name]
		var client *mcp.Client
		if l != nil && l.client != nil && (forbidden != nil || l.calls == 0 && time.Since(l.used) > idle) {
			client, l.client = l.client, nil
		}
		s.mu.Unlock()
		if client != nil {
			client.Close()
		}
	}
}

// tools are the tools of a server that the model may ask for.
func (s *Servers) tools(ctx context.Context, name string) ([]Tool, error) {
	x, err := s.row(ctx, name)
	if err != nil {
		return nil, err
	}
	l, err := s.start(ctx, x)
	if err != nil {
		return nil, err
	}
	s.mu.Lock()
	listed := l.tools
	s.mu.Unlock()
	var out []Tool
	for _, t := range compare(x.Tools, listed) {
		if t.Use == ToolAsk || t.Use == ToolAlways {
			out = append(out, Tool{Name: callName(name, t.Name), Description: cut(cmp.Or(t.Description, t.Title, t.Name), maxDescribe), Parameters: t.Parameters,
				server: &serverTool{label: name, ServerTool: t}})
		}
	}
	if len(out) == 0 {
		return nil, errors.New("none of its tools is approved and on")
	}
	return out, nil
}

// serverTool is where a tool of a server comes from.
type serverTool struct {
	label string
	ServerTool
}

// asks: whether the person has to say yes to a call now. The answer is read
// again each time, since they can change it while a run goes on.
func (s *Servers) asks(ctx context.Context, t *serverTool) (bool, row, error) {
	x, err := s.row(ctx, t.label)
	if err != nil {
		return true, x, err
	}
	if _, err := s.may(x); err != nil {
		return true, x, err
	}
	i := slices.IndexFunc(x.Tools, func(a ServerTool) bool { return a.Name == t.Name && a.Digest == t.Digest })
	if i < 0 || x.Tools[i].Use == ToolOff {
		return true, x, errors.New("this tool isn't approved, or is turned off")
	}
	return x.Tools[i].Use != ToolAlways || !x.Tools[i].Reads, x, nil
}

// call uses a tool, which asks has allowed.
func (s *Servers) call(ctx context.Context, t *serverTool, x row, arguments json.RawMessage) (string, error) {
	l, err := s.start(ctx, x)
	if err != nil {
		return "", err
	}
	s.mu.Lock()
	client := l.client
	same := slices.ContainsFunc(l.tools, func(a ServerTool) bool { return a.Name == t.Name && a.Digest == t.Digest })
	l.calls++
	s.mu.Unlock()
	defer func() {
		s.mu.Lock()
		l.calls--
		l.used = time.Now()
		if client != nil {
			l.said = client.Said()
		}
		s.mu.Unlock()
	}()
	if client == nil {
		return "", mcp.ErrGone
	}
	if !same {
		return "", errors.New("this tool was changed since it was approved")
	}
	limited, done := context.WithTimeout(ctx, callTime)
	defer done()
	text, failed, err := client.Call(limited, t.Name, arguments)
	switch {
	case err != nil && ctx.Err() == nil && errors.Is(err, context.DeadlineExceeded):
		return "", fmt.Errorf("the tool didn't answer within %s; it may still have done what it was asked", callTime)
	case err != nil:
		return "", err
	}
	if text = strings.ToValidUTF8(text, ""); len(text) > maxAnswer {
		text = cut(text, maxAnswer) + "\n[There is more, which is left out.]"
	}
	if failed {
		return "", errors.New(cmp.Or(text, "the tool didn't work"))
	}
	return cmp.Or(text, "The tool is done, and says nothing."), nil
}

var notInName = regexp.MustCompile(`[^A-Za-z0-9_-]`)

// callName is a tool's name for the model, which takes only some letters and
// 64 of them. It is always the same for a tool, and never one of another.
func callName(server, tool string) string {
	name := notInName.ReplaceAllString(server+"__"+tool, "_")
	if name != server+"__"+tool || len(name) > 64 {
		name = name[:min(len(name), 55)] + "_" + Digest([]byte(server + "/" + tool))[:8]
	}
	return name
}
