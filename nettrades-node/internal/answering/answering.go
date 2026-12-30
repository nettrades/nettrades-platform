// =============================================================================
// FILE: nettrades-node/internal/answering/answering.go
// PURPOSE:
//
//	This computer answers questions of other people in the organisation (#611,
//	ADR-024), one at a time, with the model that is loaded.
//
//	WHEN. An administrator lets this computer answer, and the person at it has
//	nothing against it (answer_others, internal/policy). The person comes
//	first: no question is taken while they use the model or have paused the
//	NODE, and a model is never loaded for somebody else. An answer that has
//	begun goes on beside the person's own.
//
//	HOW. The NODE waits at its Coordinator for a question (coordlink.Work),
//	gives it to the engine unchanged, and sends the answer on while it is
//	written, with the model's name as the Coordinator knows it. The engine is always the one on this computer.
//
//	Questions and answers are in no log and in no file. Whoever manages the
//	computer could still read them in its memory; the administrator is told
//	that before they turn it on.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package answering

import (
	"bufio"
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"math/rand/v2"
	"net/http"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/coordlink"
)

// The kinds of a frame (src/core/node_work.py).
const (
	head  = 'H'
	data  = 'D'
	alive = 'A'
	end   = 'E'
)

const (
	pieceMax  = 32 << 10
	aliveEach = 4 * time.Second // the Coordinator waits 15 s
	look      = 500 * time.Millisecond
	waitMin   = time.Second
	waitMax   = time.Minute
)

// What Status says.
const (
	Off       = "off"        // an administrator hasn't let this computer answer
	Refused   = "refused"    // the person doesn't want it
	NoModel   = "no_model"   // none is loaded
	NotOurs   = "not_ours"   // the Coordinator doesn't have the loaded model
	Busy      = "busy"       // the person uses the model, or has paused it
	Waiting   = "waiting"    // for a question
	Answering = "answering"  // a question
	Trouble   = "no_contact" // the Coordinator can't be reached
)

// Status is for GET /health and the Launcher: numbers, and nothing of what was
// asked.
type Status struct {
	State    string `json:"state"`
	Answered int    `json:"answered"` // since the NODE started
}

// Coordinator gives questions and takes answers (coordlink.Work).
type Coordinator interface {
	Next(ctx context.Context, sha256 string) (*coordlink.Question, error)
	Answer(ctx context.Context, job string, frames io.Reader) error
}

// Worker answers. All its functions are set before Run.
type Worker struct {
	Coordinator Coordinator
	Asked       func() bool // an administrator lets this computer answer
	Wanted      func() bool // the person has nothing against it
	Free        func() bool // the person doesn't need the model now
	// Model is the one that is loaded and its SHA-256; "" for none.
	Model func(context.Context) (name, sha256 string)
	// Begin is called before the engine is asked, and done after it.
	Begin func(context.Context) (done func(), err error)
	// Engine is the address and the key of the engine, while it has this model.
	Engine func(ctx context.Context, model string) (base, key string, err error)
	Logf   func(string, ...any)

	mu     sync.Mutex
	status Status
}

// Status returns what the worker does now.
func (w *Worker) Status() Status {
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.status.State == "" {
		return Status{State: Off}
	}
	return w.status
}

func (w *Worker) is(state string) {
	w.mu.Lock()
	defer w.mu.Unlock()
	w.status.State = state
}

// ready says why no question is taken now, or "" and the model.
func (w *Worker) ready(ctx context.Context) (why, model, sha256 string) {
	switch {
	case !w.Asked():
		return Off, "", ""
	case !w.Wanted():
		return Refused, "", ""
	case !w.Free():
		return Busy, "", ""
	}
	if model, sha256 = w.Model(ctx); model == "" || sha256 == "" {
		return NoModel, "", ""
	}
	return "", model, sha256
}

// Run answers until ctx ends.
func (w *Worker) Run(ctx context.Context) {
	wait := waitMin
	for ctx.Err() == nil {
		why, model, sha256 := w.ready(ctx)
		if why != "" {
			w.is(why)
			rest(ctx, look)
			continue
		}
		if w.Status().State != Trouble { // until it is known to work again
			w.is(Waiting)
		}
		began := time.Now()
		q, err := w.next(ctx, model, sha256)
		switch {
		case ctx.Err() != nil:
			return
		case errors.Is(err, context.Canceled): // something changed here
			continue
		case errors.Is(err, coordlink.ErrNotOurs):
			// Asked again when another model is loaded, and now and then: an
			// administrator can add this one.
			w.is(NotOurs)
			until(ctx, waitMax, func() bool { _, s := w.Model(ctx); return s != sha256 || !w.Asked() })
			continue
		case errors.Is(err, coordlink.ErrNotAsked):
			w.is(Off)
			rest(ctx, 10*time.Second) // the next heartbeat brings it here too
			continue
		case err != nil:
			w.is(Trouble)
			// Not all at the same moment when the Coordinator is back.
			rest(ctx, wait/2+rand.N(wait/2))
			wait = min(2*wait, waitMax)
			continue
		}
		wait = waitMin
		w.is(Waiting)
		if q == nil {
			if time.Since(began) < waitMin { // it stops, or has just started
				rest(ctx, waitMin)
			}
			continue
		}
		w.is(Answering)
		if w.answer(ctx, model, q) {
			w.mu.Lock()
			w.status.Answered++
			w.mu.Unlock()
		}
	}
}

// next waits for a question for as long as this computer is ready for one.
func (w *Worker) next(parent context.Context, model, sha256 string) (*coordlink.Question, error) {
	ctx, cancel := context.WithCancel(parent)
	defer cancel()
	stopped := make(chan struct{})
	go func() {
		defer close(stopped)
		until(ctx, 0, func() bool {
			why, m, s := w.ready(ctx)
			return why != "" || m != model || s != sha256
		})
		cancel()
	}()
	q, err := w.Coordinator.Next(ctx, sha256)
	cancel()
	<-stopped
	if err != nil && parent.Err() == nil && errors.Is(err, context.Canceled) {
		return nil, context.Canceled
	}
	return q, err
}

// answer asks the engine and sends its answer on. It reports whether the
// whole answer was sent.
func (w *Worker) answer(parent context.Context, model string, q *coordlink.Question) bool {
	ctx, cancel := context.WithCancel(parent)
	defer cancel()
	read, write := io.Pipe()
	out := &frames{w: write}
	answered := false
	done := make(chan struct{})
	go func() {
		defer close(done)
		thinks, stop := context.WithCancel(ctx)
		beat := make(chan struct{})
		go func() { // the Coordinator hears of this computer while the model thinks
			defer close(beat)
			for out.send(alive, nil) == nil && rest(thinks, aliveEach) {
			}
		}()
		all, err := w.ask(ctx, model, q.Request, out)
		stop()
		<-beat
		if err == nil {
			err = out.send(end, nil)
		}
		_ = write.CloseWithError(err) // nil: the end
		answered = all && err == nil
	}()
	err := w.Coordinator.Answer(ctx, q.Job, read)
	cancel()
	_ = read.CloseWithError(errors.New("nobody reads this any more"))
	<-done
	if err != nil && answered {
		w.Logf("an answer for the organisation didn't reach the Coordinator: %v", err)
	}
	return err == nil && answered
}

// errNotNow is told to the Coordinator, which asks another computer.
var errNotNow = errors.New("this computer doesn't answer now")

// ask sends on what the engine answers, without the end. It reports false when
// the engine didn't answer and another computer is to be asked.
func (w *Worker) ask(ctx context.Context, model string, question []byte, out *frames) (bool, error) {
	resp, done, err := w.open(ctx, model, question)
	if err != nil {
		if ctx.Err() != nil {
			return false, ctx.Err()
		}
		if !errors.Is(err, errNotNow) {
			w.Logf("a question of the organisation couldn't be answered: %v", err)
		}
		return false, out.head(0, "")
	}
	defer done()
	defer resp.Body.Close()
	if err := out.head(resp.StatusCode, resp.Header.Get("Content-Type")); err != nil {
		return false, err
	}
	named := names(model, question)
	lines := bufio.NewReader(resp.Body)
	for {
		// A streamed answer comes in lines; one that isn't is one line.
		line, err := lines.ReadBytes('\n')
		for piece := range slices.Chunk(named(line), pieceMax) {
			if err := out.send(data, piece); err != nil {
				return false, err
			}
		}
		if err == io.EOF {
			return true, nil
		}
		if err != nil {
			return false, err // the connection ends without the end of the answer
		}
	}
}

// names returns what puts the name that the caller asked for in the place of
// the file name on this computer, which is nobody else's business. A quotation
// mark in the text of an answer has a backslash, so only the field is changed.
func names(model string, question []byte) func(line []byte) []byte {
	var asked struct {
		Model string `json:"model"`
	}
	if json.Unmarshal(question, &asked) != nil || asked.Model == "" {
		return func(line []byte) []byte { return line }
	}
	ours, _ := json.Marshal(model)
	theirs, _ := json.Marshal(asked.Model)
	field := []byte(`"model":`)
	return func(line []byte) []byte {
		return bytes.ReplaceAll(line, append(field[:len(field):len(field)], ours...), append(field[:len(field):len(field)], theirs...))
	}
}

// open gives the question to the engine. done is called after its answer.
func (w *Worker) open(ctx context.Context, model string, question []byte) (resp *http.Response, done func(), err error) {
	ended, err := w.Begin(ctx)
	if err != nil {
		return nil, nil, err
	}
	defer func() {
		if err != nil {
			ended()
		}
	}()
	// The model may have been stopped meanwhile. It isn't loaded for this.
	if now, _ := w.Model(ctx); now != model {
		return nil, nil, errNotNow
	}
	base, key, err := w.Engine(ctx, model)
	if err != nil {
		return nil, nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, strings.TrimSuffix(base, "/")+"/v1/chat/completions", bytes.NewReader(question))
	if err != nil {
		return nil, nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	if key != "" {
		req.Header.Set("Authorization", "Bearer "+key)
	}
	resp, err = engine.Do(req)
	return resp, ended, err
}

// engine reaches the engine on this computer, never through a proxy.
var engine = &http.Client{
	Transport:     &http.Transport{Proxy: nil, DisableCompression: true},
	CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
}

// frames writes them one after the other, whoever sends them.
type frames struct {
	mu sync.Mutex
	w  io.Writer
}

func (f *frames) send(kind byte, content []byte) error {
	b := make([]byte, 5, 5+len(content))
	b[0] = kind
	binary.BigEndian.PutUint32(b[1:], uint32(len(content)))
	f.mu.Lock()
	defer f.mu.Unlock()
	_, err := f.w.Write(append(b, content...))
	return err
}

func (f *frames) head(status int, kind string) error {
	b, _ := json.Marshal(map[string]any{"status": status, "type": kind})
	return f.send(head, b)
}

// rest waits, and reports whether ctx still goes on.
func rest(ctx context.Context, d time.Duration) bool {
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return false
	case <-t.C:
		return true
	}
}

// until waits for something to be so, for at most d (0: without a limit).
func until(ctx context.Context, d time.Duration, so func() bool) {
	for began := time.Now(); rest(ctx, look) && !so(); {
		if d > 0 && time.Since(began) >= d {
			return
		}
	}
}
