// =============================================================================
// FILE: nettrades-node/internal/answering/answering.go
// PURPOSE:
//
//	This computer answers questions of other people in the organisation (#611,
//	ADR-024) with the model that is loaded: one at a time while somebody is at
//	the computer, several beside each other when nobody is (#944, room.go).
//
//	WHEN. An administrator lets this computer answer, and the person at it has
//	nothing against it (answer_others, internal/policy). The person comes
//	first: no question is taken while they use the model or have paused the
//	NODE, and a model is never loaded for somebody else. An answer that has
//	begun goes on beside the person's own.
//
//	HOW. The NODE waits at its Coordinator for a question (coordlink.Work),
//	gives it to the engine unchanged, and sends the answer on while it is
//	written, with the model's name as the Coordinator knows it. The engine is
//	always the one on this computer.
//
//	SEVERAL AT ONCE. There are Most lanes, each with a connection of its own, so
//	that an answer reaches the replica of the Coordinator that has the question.
//	One lane at a time waits for a question (w.turn). When it has one that fits,
//	the next lane waits for another, if this computer may answer that many now.
//	So a computer has one open request while it is idle, however many answers it
//	could write, and the Coordinator can share the questions out evenly.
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
	"sync/atomic"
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
	Now      int    `json:"now"`      // answers that are being written
	Answered int    `json:"answered"` // since the NODE started
}

// Coordinator gives questions and takes answers (coordlink.Work).
type Coordinator interface {
	// busy is how many answers this computer writes now.
	Next(ctx context.Context, sha256 string, busy int) (*coordlink.Question, error)
	Answer(ctx context.Context, job string, frames io.Reader) error
}

// Worker answers. All its functions are set before Run.
type Worker struct {
	Coordinator Coordinator
	// More is a further connection to the Coordinator, for each answer beside the
	// first one. nil: one at a time, always.
	More   func() (Coordinator, error)
	Asked  func() bool // an administrator lets this computer answer
	Wanted func() bool // the person has nothing against it
	// Free: the person doesn't need the model now. ours is how many requests at
	// the engine are this worker's.
	Free func(ours int) bool
	// Alone: nobody is at this computer, so it may answer several at once. nil:
	// never.
	Alone func(context.Context) bool
	// Size is what the engine can hold, while it has this model. nil: one place.
	Size func(ctx context.Context, model string) Size
	// Model is the one that is loaded and its SHA-256; "" for none.
	Model func(context.Context) (name, sha256 string)
	// Begin is called before the engine is asked, and done after it.
	Begin func(context.Context) (done func(), err error)
	// Engine is the address and the key of the engine, while it has this model.
	Engine func(ctx context.Context, model string) (base, key string, err error)
	Logf   func(string, ...any)

	room  room          // the questions that are being answered
	begun atomic.Int64  // those of them that are at the engine
	turn  chan struct{} // holds one token: the lane that has it asks

	mu     sync.Mutex
	status Status
}

// Status returns what the worker does now.
func (w *Worker) Status() Status {
	w.mu.Lock()
	defer w.mu.Unlock()
	s := w.status
	s.Now = w.room.count()
	switch {
	case s.Now > 0:
		s.State = Answering
	case s.State == "":
		s.State = Off
	}
	return s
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
	case !w.Free(int(w.begun.Load())):
		return Busy, "", ""
	}
	if model, sha256 = w.Model(ctx); model == "" || sha256 == "" {
		return NoModel, "", ""
	}
	// The first one is always allowed, so nobody asks whether somebody is here
	// unless there is a reason to know.
	if n := w.room.count(); n > 0 && n >= w.places(ctx, model) {
		return Answering, "", ""
	}
	return "", model, sha256
}

// places is how many questions may be answered at the same time now.
func (w *Worker) places(ctx context.Context, model string) int {
	if w.More == nil || w.Alone == nil || w.Size == nil || !w.Alone(ctx) {
		return 1
	}
	return min(w.Size(ctx, model).Places, Most)
}

// Run answers until ctx ends.
func (w *Worker) Run(ctx context.Context) {
	w.turn = make(chan struct{}, 1)
	w.turn <- struct{}{}
	lanes := []Coordinator{w.Coordinator}
	for w.More != nil && len(lanes) < Most {
		c, err := w.More()
		if err != nil {
			w.Logf("WARNING: fewer answers for others at the same time: %v", err)
			break
		}
		lanes = append(lanes, c)
	}
	var all sync.WaitGroup
	for _, c := range lanes {
		all.Go(func() {
			for ctx.Err() == nil {
				select {
				case <-w.turn:
				case <-ctx.Done():
					return
				}
				var once sync.Once
				pass := func() { once.Do(func() { w.turn <- struct{}{} }) }
				if model, q := w.take(ctx, c); q != nil && w.answer(ctx, c, model, q, pass) {
					w.mu.Lock()
					w.status.Answered++
					w.mu.Unlock()
				}
				pass()
			}
		})
	}
	all.Wait()
}

// take waits until there is a question for this computer. nil: ctx has ended.
func (w *Worker) take(ctx context.Context, c Coordinator) (string, *coordlink.Question) {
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
		q, err := w.next(ctx, c, model, sha256)
		switch {
		case ctx.Err() != nil:
			return "", nil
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
		return model, q
	}
	return "", nil
}

// next waits for a question for as long as this computer is ready for one.
func (w *Worker) next(parent context.Context, c Coordinator, model, sha256 string) (*coordlink.Question, error) {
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
	q, err := c.Next(ctx, sha256, w.room.count())
	cancel()
	<-stopped
	if err != nil && parent.Err() == nil && errors.Is(err, context.Canceled) {
		return nil, context.Canceled
	}
	return q, err
}

// answer asks the engine and sends its answer on. It reports whether the
// whole answer was sent. pass is called when the question has its place, so that
// another lane may ask for the next one.
func (w *Worker) answer(parent context.Context, c Coordinator, model string, q *coordlink.Question, pass func()) bool {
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
		all, err := w.ask(ctx, model, q.Request, out, pass)
		stop()
		<-beat
		if err == nil {
			err = out.send(end, nil)
		}
		_ = write.CloseWithError(err) // nil: the end
		answered = all && err == nil
	}()
	err := c.Answer(ctx, q.Job, read)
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
func (w *Worker) ask(ctx context.Context, model string, question []byte, out *frames, pass func()) (bool, error) {
	mine, err := w.enter(ctx, model, question)
	if err == nil {
		defer w.room.leave(mine)
		pass()
	}
	var resp *http.Response
	var done func()
	if err == nil {
		resp, done, err = w.open(ctx, model, question)
	}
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
		if len(line) > 2 {
			mine.written.Add(1) // a line of a stream is a token, or a few
		}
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

// enter waits until this question fits beside those that are being answered.
// Meanwhile the Coordinator hears that the computer is there (answer).
func (w *Worker) enter(ctx context.Context, model string, question []byte) (*one, error) {
	// The person may have asked their model in the moment when this question came.
	if !w.Free(int(w.begun.Load())) {
		return nil, errNotNow
	}
	size := Size{Places: 1}
	if w.Size != nil {
		size = w.Size(ctx, model)
	}
	mine := needed(question, size.Context)
	if w.room.take(mine, size.Context) {
		return mine, nil
	}
	ctx, cancel := context.WithTimeout(ctx, roomWait)
	defer cancel()
	for rest(ctx, look) {
		if !w.Free(int(w.begun.Load())) {
			break // the person has come back to the model
		}
		if w.room.take(mine, size.Context) {
			return mine, nil
		}
	}
	return nil, errNotNow
}

// open gives the question to the engine. done is called after its answer.
func (w *Worker) open(ctx context.Context, model string, question []byte) (resp *http.Response, done func(), err error) {
	w.begun.Add(1)
	end, err := w.Begin(ctx)
	if err != nil {
		w.begun.Add(-1)
		return nil, nil, err
	}
	ended := func() { end(); w.begun.Add(-1) }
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
	b := append([]byte{kind, 0, 0, 0, 0}, content...)
	binary.BigEndian.PutUint32(b[1:], uint32(len(content)))
	f.mu.Lock()
	defer f.mu.Unlock()
	_, err := f.w.Write(b)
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
