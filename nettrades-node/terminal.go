// =============================================================================
// FILE: nettrades-node/terminal.go
// PURPOSE:
//   The NODE for a person at a terminal, on a computer without a screen
//   (issue #673):
//
//     nettrades-node status              is it running, with which model
//     nettrades-node models              the models here, and those to download
//     nettrades-node get [NAME]          download one; without a name, the best
//                                        one for this computer
//     nettrades-node ask "QUESTION"      ask the model on this computer
//
//   They are clients of the daemon that runs already (the service, or the one
//   the Launcher started) and use the same API as the Launcher, on the
//   loopback address, with the API token of the person who runs them. So the
//   organisation's rules hold here too: the daemon checks them.
//
//   The token is sent only to a daemon of the same account: on a computer
//   that several people use, another program could listen on that port
//   (ownListener).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/netip"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/catalog"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/hostsafety"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/models"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/secrets"
)

const gigabyte = 1 << 30

// maxQuestion is the most text "ask" reads from standard input.
const maxQuestion = 4 << 20

// terminal is one command: the daemon it talks to and where it writes.
// The answer goes to out and everything else to say, so that a script can
// use what "ask" prints.
type terminal struct {
	base    string
	token   string
	list    string // the file with the tested models
	in      io.Reader
	out     io.Writer
	say     io.Writer
	live    bool          // a person watches: show progress on one line
	refresh time.Duration // how often progress is asked for
}

// terminalCmd runs status, models, get or ask.
func terminalCmd(cmd string, args []string) int {
	fs := flag.NewFlagSet(cmd, flag.ContinueOnError)
	addr := fs.String("addr", DefaultAddr, "the NODE's address on this computer")
	tokenFile := fs.String("token-file", "", "the file with the NODE's API token, when it runs with --token-file")
	var from, model string
	if cmd == "get" {
		fs.StringVar(&from, "from", "huggingface", "the site: huggingface or modelscope")
	}
	if cmd == "ask" {
		fs.StringVar(&model, "model", "", "the model that answers (default: the one that is loaded, or the only one)")
	}
	if err := fs.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return 0
		}
		return 2
	}
	a, err := netip.ParseAddrPort(*addr)
	if err != nil || !a.Addr().IsLoopback() {
		fmt.Fprintln(os.Stderr, "--addr must be a loopback address and a port, such as "+DefaultAddr)
		return 2
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	t := &terminal{base: "http://" + a.String(), list: besideExe(catalog.File),
		in: os.Stdin, out: os.Stdout, say: os.Stderr, live: isTerminal(os.Stderr), refresh: time.Second}
	if err := t.connect(a, *tokenFile); err == nil {
		err = t.run(ctx, cmd, fs.Args(), from, model)
		if err == nil {
			return 0
		}
		if ctx.Err() != nil {
			fmt.Fprintln(os.Stderr)
			return 130
		}
		fmt.Fprintln(os.Stderr, err)
	} else {
		fmt.Fprintln(os.Stderr, err)
	}
	return 1
}

// besideExe is the path of a file in this program's folder.
func besideExe(name string) string {
	exe, err := os.Executable()
	if err != nil {
		return name
	}
	return filepath.Join(filepath.Dir(exe), name)
}

// isTerminal reports whether a person sees what is written to f.
func isTerminal(f *os.File) bool {
	fi, err := f.Stat()
	return err == nil && fi.Mode()&os.ModeCharDevice != 0
}

// errNotRunning says how to start the NODE.
var errNotRunning = errors.New("the NODE isn't running. Start the Launcher, or the service: " + startHint)

// connect finds the daemon and reads its token. It never makes a token: a
// daemon that runs has one already.
func (t *terminal) connect(a netip.AddrPort, tokenFile string) error {
	own, err := ownListener(a)
	switch {
	case errors.Is(err, os.ErrNotExist):
		return errNotRunning
	case err != nil:
		return fmt.Errorf("can't tell whose program listens on %s: %w", a, err)
	case !own:
		return fmt.Errorf("the program on %s belongs to another account, so it gets no token from here. Give your NODE a port of its own: nettrades-node install --addr 127.0.0.1:PORT, and --addr with this command", a)
	}
	stores := []secrets.Store{secrets.FileStore{Path: tokenFile}}
	if tokenFile == "" {
		if stores, err = secrets.Default(); err != nil {
			return err
		}
	}
	for _, s := range stores {
		if token, err := s.Get(); err == nil {
			t.token = token
			return nil
		}
	}
	return errors.New("no API token of a NODE was found for this account: run this as the person who installed it")
}

func (t *terminal) run(ctx context.Context, cmd string, args []string, from, model string) error {
	switch {
	case cmd == "ask":
		return t.ask(ctx, strings.Join(args, " "), model)
	case cmd == "get" && len(args) <= 1:
		return t.get(ctx, strings.Join(args, ""), from)
	case cmd == "models" && len(args) == 0:
		return t.models(ctx)
	case cmd == "status" && len(args) == 0:
		return t.status(ctx)
	}
	return fmt.Errorf("too many arguments: %q", args)
}

// call sends one request. The caller closes the body of the answer; a
// status of 400 and above is an error with the daemon's own words.
func (t *terminal) call(ctx context.Context, method, path string, body any) (*http.Response, error) {
	var r io.Reader
	if body != nil {
		b, err := json.Marshal(body)
		if err != nil {
			return nil, err
		}
		r = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(ctx, method, t.base+path, r)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+t.token)
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	// No proxy and no redirects: this only ever talks to this computer.
	c := http.Client{Transport: &http.Transport{}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	resp, err := c.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, errNotRunning
	}
	if resp.StatusCode >= 300 {
		defer resp.Body.Close()
		b, _ := io.ReadAll(io.LimitReader(resp.Body, 64<<10))
		return nil, errors.New(saysWhat(b, resp.Status))
	}
	return resp, nil
}

// saysWhat takes the message out of an error answer: {"error": "text"} from
// the daemon, {"error": {"message": "text"}} from the engine.
func saysWhat(body []byte, status string) string {
	var e struct {
		Error json.RawMessage `json:"error"`
	}
	if json.Unmarshal(body, &e) == nil {
		var text string
		var object struct {
			Message string `json:"message"`
		}
		if json.Unmarshal(e.Error, &text) == nil && text != "" {
			return text
		}
		if json.Unmarshal(e.Error, &object) == nil && object.Message != "" {
			return object.Message
		}
	}
	return "the NODE answered " + status
}

// read gets a JSON answer.
func (t *terminal) read(ctx context.Context, method, path string, body, into any) error {
	resp, err := t.call(ctx, method, path, body)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	return json.NewDecoder(resp.Body).Decode(into)
}

// here is a model on this computer, as GET /v1/models lists it.
type here struct {
	ID   string `json:"id"`
	Size int64  `json:"size_bytes"`
}

func (t *terminal) installed(ctx context.Context) ([]here, error) {
	var l struct {
		Data []here `json:"data"`
	}
	err := t.read(ctx, http.MethodGet, "/v1/models", nil, &l)
	return l.Data, err
}

func gb(n int64) string { return fmt.Sprintf("%.1f GB", float64(n)/gigabyte) }

func (t *terminal) status(ctx context.Context) error {
	var h struct {
		Version string `json:"version"`
		Model   string `json:"model"`
		NotUsed string `json:"card_not_used"`
	}
	if err := t.read(ctx, http.MethodGet, "/health", nil, &h); err != nil {
		return err
	}
	var g gpu.Result
	if err := t.read(ctx, http.MethodGet, "/v1/gpus", nil, &g); err != nil {
		return err
	}
	have, err := t.installed(ctx)
	if err != nil {
		return err
	}
	fmt.Fprintf(t.out, "The NODE runs (version %s, %s).\n", h.Version, strings.TrimPrefix(t.base, "http://"))
	for _, c := range g.GPUs {
		memory := "shares the computer's memory"
		if !c.Unified && c.VRAMTotalMiB > 0 {
			memory = gb(c.VRAMTotalMiB << 20)
		}
		fmt.Fprintf(t.out, "Graphics card: %s, %s\n", c.Name, memory)
	}
	for tool, e := range g.Errors {
		fmt.Fprintf(t.out, "Graphics card not read (%s): %s\n", tool, e)
	}
	if h.NotUsed != "" {
		fmt.Fprintln(t.out, h.NotUsed)
	}
	if h.Model == "" {
		h.Model = "none"
	}
	fmt.Fprintf(t.out, "Models here: %d. Loaded: %s\n", len(have), h.Model)
	if len(have) == 0 {
		fmt.Fprintln(t.out, "Next: nettrades-node get")
	}
	return nil
}

func (t *terminal) models(ctx context.Context) error {
	have, err := t.installed(ctx)
	if err != nil {
		return err
	}
	known, err := catalog.Load(t.list)
	if err != nil {
		return err
	}
	got := map[string]bool{}
	fmt.Fprintln(t.out, "On this computer:")
	for _, h := range have {
		got[h.ID] = true
		name := h.ID
		if m, ok := catalog.Find(known, h.ID); ok {
			name = m.Short
		}
		fmt.Fprintf(t.out, "  %-18s %8s\n", name, gb(h.Size))
	}
	if len(have) == 0 {
		fmt.Fprintln(t.out, "  none yet")
	}
	best, _, _ := t.recommend(ctx, known)
	fmt.Fprintln(t.out, "To download (nettrades-node get NAME):")
	for _, m := range known {
		if got[m.Filename] {
			continue
		}
		mark := ""
		if m.Short == best.Short {
			mark = "The best for this computer. "
		}
		fmt.Fprintf(t.out, "  %-18s %8s  %s%s %s, %s.\n", m.Short, gb(m.Size), mark, m.About, m.Maker, m.Licence)
	}
	return nil
}

// recommend asks the daemon what this computer has.
func (t *terminal) recommend(ctx context.Context, known []catalog.Model) (catalog.Model, string, bool) {
	var g gpu.Result
	if err := t.read(ctx, http.MethodGet, "/v1/gpus", nil, &g); err != nil {
		g.Errors = map[string]string{"daemon": err.Error()}
	}
	// A card that the engine can't use counts for nothing (#934): a model that was
	// chosen for it would be far too slow on the processor.
	var h struct {
		NotUsed string `json:"card_not_used"`
	}
	if err := t.read(ctx, http.MethodGet, "/health", nil, &h); err == nil && h.NotUsed != "" {
		g.GPUs = nil
	}
	free := struct {
		Bytes int64 `json:"free_bytes"`
	}{-1}
	if err := t.read(ctx, http.MethodGet, "/v1/models/download", nil, &free); err != nil {
		free.Bytes = -1
	}
	return catalog.Recommend(known, g, hostsafety.TotalRAM(), free.Bytes)
}

// get downloads a tested model and waits until it is complete and checked.
// Ctrl+C pauses the download; the same command continues it.
func (t *terminal) get(ctx context.Context, name, from string) error {
	known, err := catalog.Load(t.list)
	if err != nil {
		return err
	}
	var m catalog.Model
	if name == "" {
		best, why, ok := t.recommend(ctx, known)
		if !ok {
			return fmt.Errorf("%s. To choose one yourself: nettrades-node models", why)
		}
		m = best
		fmt.Fprintf(t.say, "%s, %s: %s.\n", m.Name, gb(m.Size), why)
	} else if found, ok := catalog.Find(known, name); ok {
		m = found
	} else {
		return fmt.Errorf("no model is called %q. The names: nettrades-node models. Another GGUF file can be put into the folder %s", name, filepath.Join(defaultDataDir(), "models"))
	}
	have, err := t.installed(ctx)
	if err != nil {
		return err
	}
	for _, h := range have {
		if h.ID == m.Filename {
			fmt.Fprintf(t.say, "%s is on this computer already.\n", m.Name)
			return nil
		}
	}
	url, err := m.URL(from)
	if err != nil {
		return err
	}
	// A download that is there already goes on: another command, or the
	// Launcher, may have started it.
	var all struct {
		Downloads []models.Job `json:"downloads"`
	}
	if err := t.read(ctx, http.MethodGet, "/v1/models/download", nil, &all); err != nil {
		return err
	}
	var job models.Job
	for _, j := range all.Downloads {
		if j.Filename == m.Filename && j.State == models.StateRunning {
			job = j
		}
	}
	if job.ID == "" {
		if err := t.read(ctx, http.MethodPost, "/v1/models/download", models.Request{URL: url, Filename: m.Filename, SHA256: m.SHA256}, &job); err != nil {
			return err
		}
	}
	if err := t.follow(ctx, job, m); err != nil {
		return err
	}
	fmt.Fprintf(t.say, "%s is ready. Ask it something: nettrades-node ask \"What can you do?\"\n", m.Name)
	return nil
}

// follow shows a download until it has ended.
func (t *terminal) follow(ctx context.Context, job models.Job, m catalog.Model) error {
	tick := time.NewTicker(t.refresh)
	defer tick.Stop()
	shown := int64(-1)
	for {
		if job.State != models.StateRunning {
			break
		}
		percent := job.Downloaded * 100 / m.Size
		switch {
		case t.live:
			note := ""
			if job.Phase == models.PhaseWaiting {
				note = "  waiting for the connection"
			}
			fmt.Fprintf(t.say, "\r\033[K%3d %%  %s of %s  %.1f MB/s%s", percent, gb(job.Downloaded), gb(m.Size), float64(job.Speed)/1e6, note)
		case percent/10 != shown: // a log: one line for every tenth
			shown = percent / 10
			fmt.Fprintf(t.say, "%d %% of %s\n", percent, gb(m.Size))
		}
		select {
		case <-ctx.Done():
			// The daemon would go on by itself; the person asked to stop.
			c, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			if resp, err := t.call(c, http.MethodPost, "/v1/models/download/"+job.ID+"/pause", nil); err == nil {
				resp.Body.Close()
				fmt.Fprint(t.say, "\nPaused. The same command continues the download.")
			}
			return ctx.Err()
		case <-tick.C:
		}
		if err := t.read(ctx, http.MethodGet, "/v1/models/download/"+job.ID, nil, &job); err != nil && ctx.Err() == nil {
			return err
		}
	}
	if t.live {
		fmt.Fprint(t.say, "\r\033[K")
	}
	switch job.State {
	case models.StateDone:
		return nil
	case models.StatePaused:
		return errors.New("the download was paused. The same command continues it")
	}
	return fmt.Errorf("the download failed: %s", job.Error)
}

// pick is the model that answers: the one that was named, the one that is
// loaded, or the only one there is.
func (t *terminal) pick(ctx context.Context, name string) (string, error) {
	have, err := t.installed(ctx)
	if err != nil {
		return "", err
	}
	if len(have) == 0 {
		return "", errors.New("there is no model on this computer yet: nettrades-node get")
	}
	known, _ := catalog.Load(t.list) // only for the short names
	if name != "" {
		file := name
		if m, ok := catalog.Find(known, name); ok {
			file = m.Filename
		}
		for _, h := range have {
			if strings.EqualFold(h.ID, file) {
				return h.ID, nil
			}
		}
		return "", fmt.Errorf("the model %q isn't on this computer. Those that are: nettrades-node models", name)
	}
	var h struct {
		Model string `json:"model"`
	}
	if err := t.read(ctx, http.MethodGet, "/health", nil, &h); err != nil {
		return "", err
	}
	if h.Model != "" {
		return h.Model, nil
	}
	if len(have) == 1 {
		return have[0].ID, nil
	}
	return "", errors.New("there is more than one model here. Name one with --model: nettrades-node models lists them")
}

// ask sends one question and prints the answer while it is written.
func (t *terminal) ask(ctx context.Context, question, name string) error {
	if question == "" {
		b, err := io.ReadAll(io.LimitReader(t.in, maxQuestion+1))
		if err != nil {
			return err
		}
		if len(b) > maxQuestion {
			return errors.New("the question is longer than 4 MB")
		}
		question = strings.TrimSpace(string(b))
	}
	if question == "" {
		return errors.New(`there is no question: nettrades-node ask "QUESTION"`)
	}
	model, err := t.pick(ctx, name)
	if err != nil {
		return err
	}
	if t.live {
		fmt.Fprint(t.say, "...")
	}
	resp, err := t.call(ctx, http.MethodPost, "/v1/chat/completions", map[string]any{
		"model": model, "stream": true,
		"messages": []map[string]string{{"role": "user", "content": question}},
	})
	if t.live {
		fmt.Fprint(t.say, "\r\033[K")
	}
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	return t.print(resp.Body)
}

// print writes the answer from the stream of events. What a model thinks
// first isn't part of its answer: a person who watches sees that it thinks.
func (t *terminal) print(body io.Reader) error {
	lines := bufio.NewScanner(body)
	lines.Buffer(nil, 4<<20)
	thinking, wrote, ended := false, false, false
	quiet := func() {
		if thinking && t.live {
			fmt.Fprint(t.say, "\r\033[K")
		}
		thinking = false
	}
	for lines.Scan() {
		data, ok := strings.CutPrefix(lines.Text(), "data:")
		if data = strings.TrimSpace(data); !ok || data == "" {
			continue
		}
		if data == "[DONE]" {
			ended = true
			break
		}
		var e struct {
			Error   json.RawMessage `json:"error"`
			Choices []struct {
				Delta struct {
					Content  string `json:"content"`
					Thinking string `json:"reasoning_content"`
				} `json:"delta"`
				Finish string `json:"finish_reason"`
			} `json:"choices"`
		}
		if err := json.Unmarshal([]byte(data), &e); err != nil {
			return fmt.Errorf("the NODE sent something that can't be read: %w", err)
		}
		if len(e.Error) > 0 {
			quiet()
			return errors.New(saysWhat([]byte(data), "an error"))
		}
		for _, c := range e.Choices {
			if c.Delta.Thinking != "" && !thinking && !wrote {
				thinking = true
				if t.live {
					fmt.Fprint(t.say, "Thinking ...")
				}
			}
			if c.Delta.Content != "" {
				quiet()
				wrote = true
				fmt.Fprint(t.out, printable(c.Delta.Content))
			}
			ended = ended || c.Finish != ""
			if c.Finish == "length" {
				defer fmt.Fprintln(t.say, "The answer stops here: the model has no room for more.")
			}
		}
	}
	quiet()
	if wrote {
		fmt.Fprintln(t.out)
	}
	if err := lines.Err(); err != nil {
		return err
	}
	if !ended {
		return errors.New("the answer was cut off: the NODE stopped answering")
	}
	return nil
}

// printable leaves out the control characters of an answer: a terminal
// would obey them.
func printable(s string) string {
	return strings.Map(func(r rune) rune {
		if (r < ' ' && r != '\n' && r != '\t') || (r >= 0x7f && r < 0xa0) {
			return -1
		}
		return r
	}, s)
}
