// =============================================================================
// FILE: nettrades-node/internal/agent/desk.go
// PURPOSE:
//
//	Where the assistant's questions to the person wait for an answer (#645,
//	ADR-050 decision 3).
//
//	- A question is one call: it shows the change itself, and its answer
//	  counts for that call only, once.
//	- The Launcher asks for the questions and answers them, with its own
//	  token. Nobody there to ask, no answer within five minutes, or the
//	  caller gone: all of these are a no.
//	- The questions are only in memory. A NODE that restarts has none.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package agent

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"slices"
	"sync"
	"time"
)

const (
	answerTime = 5 * time.Minute  // for an answer
	awayAfter  = 15 * time.Second // without the Launcher asking: nobody is there
	stillEvery = 15 * time.Second // a sign of life for the caller meanwhile
	maxWaiting = 20               // questions at one time
)

// What becomes of a question that isn't answered with yes. The model reads it.
var (
	errNo       = errors.New("the person said no, so this was NOT done. Don't try again. Tell the person that nothing was changed")
	errLate     = errors.New("the person didn't answer in time, so this was NOT done. Tell the person that nothing was changed")
	errNobody   = errors.New("nobody can be asked now, because the NETTRADES Launcher isn't open on this computer, so this was NOT done. Tell the person that nothing was changed")
	errMany     = errors.New("too many questions are waiting for the person, so this was NOT done")
	errGone     = errors.New("the question was withdrawn")
	ErrNoAnswer = errors.New("this question isn't waiting any more")
)

// Question is a change that waits for the person's answer.
type Question struct {
	ID      string    `json:"id"`
	Run     string    `json:"run"`
	Caller  string    `json:"caller"`  // "launcher", or the ID of an application key
	Program string    `json:"program"` // the name of that key
	Tool    string    `json:"tool"`
	Until   time.Time `json:"until"`
	// Kind is "file" (the fields of Change) or "tool" (Use).
	Kind string `json:"kind"`
	Change
	Use    *Use `json:"use,omitempty"`
	answer chan bool
}

// Use is a call of a tool of a program that the person added.
type Use struct {
	Server      string `json:"server"`
	Tool        string `json:"tool"`
	Title       string `json:"title,omitempty"`
	Description string `json:"description"`
	// Arguments are all of them, letter for letter as they are sent, over
	// several lines. A text: reading and writing the JSON again could show a
	// long number, or a name that is there twice, in another way.
	Arguments string `json:"arguments"`
}

// Desk has the questions that wait.
type Desk struct {
	ctx      context.Context // the NODE runs
	mu       sync.Mutex
	waiting  []*Question
	version  uint64        // begins with the time, so it is another one after a restart
	changed  chan struct{} // closed at the next change
	watching int           // how many are asking just now
	seen     time.Time     // when the last one stopped asking
	time     time.Duration // for an answer
	away     time.Duration
	still    time.Duration
}

// NewDesk is an empty desk. When ctx ends, every question is withdrawn.
func NewDesk(ctx context.Context) *Desk {
	return &Desk{ctx: ctx, version: uint64(time.Now().UnixMilli()), changed: make(chan struct{}), time: answerTime, away: awayAfter, still: stillEvery}
}

// tell: something is new. The caller has the lock.
func (d *Desk) tell() {
	d.version++
	close(d.changed)
	d.changed = make(chan struct{})
}

// Ask puts a question and waits for its answer; nil is yes. still is called
// now and then while it waits.
func (d *Desk) Ask(ctx context.Context, q Question, still func()) error {
	id := make([]byte, 16)
	_, _ = rand.Read(id)
	q.ID, q.answer, q.Until = hex.EncodeToString(id), make(chan bool, 1), time.Now().Add(d.time).UTC()
	d.mu.Lock()
	switch {
	case d.watching == 0 && time.Since(d.seen) > d.away:
		d.mu.Unlock()
		return errNobody
	case len(d.waiting) >= maxWaiting:
		d.mu.Unlock()
		return errMany
	}
	d.waiting = append(d.waiting, &q)
	d.tell()
	d.mu.Unlock()

	late := time.NewTimer(d.time)
	defer late.Stop()
	tick := time.NewTicker(d.still)
	defer tick.Stop()
	for {
		var why error
		select {
		case yes := <-q.answer:
			if yes {
				return nil
			}
			return errNo
		case <-tick.C:
			still()
			continue
		case <-late.C:
			why = errLate
		case <-ctx.Done():
			why = errGone
		case <-d.ctx.Done():
			why = errGone
		}
		d.take(q.ID)
		return why
	}
}

// take removes a question; nil: it isn't there any more.
func (d *Desk) take(id string) *Question {
	d.mu.Lock()
	defer d.mu.Unlock()
	i := slices.IndexFunc(d.waiting, func(q *Question) bool { return q.ID == id })
	if i < 0 {
		return nil
	}
	q := d.waiting[i]
	d.waiting = slices.Delete(d.waiting, i, i+1)
	d.tell()
	return q
}

// Answer answers a question. It can be done once.
func (d *Desk) Answer(id string, yes bool) error {
	q := d.take(id)
	if q == nil {
		return ErrNoAnswer
	}
	q.answer <- yes
	return nil
}

// Questions gives those that wait, the oldest first, and the version of the
// list. When after is that version, it waits until something is new, but not
// longer than wait. Somebody who asks counts as there.
func (d *Desk) Questions(ctx context.Context, after uint64, wait time.Duration) (uint64, []Question) {
	d.mu.Lock()
	defer d.mu.Unlock()
	d.watching++
	defer func() { d.watching--; d.seen = time.Now() }()
	if after == d.version && wait > 0 {
		changed := d.changed
		d.mu.Unlock()
		enough := time.NewTimer(wait)
		select {
		case <-changed:
		case <-enough.C:
		case <-ctx.Done():
		case <-d.ctx.Done():
		}
		enough.Stop()
		d.mu.Lock()
	}
	out := make([]Question, len(d.waiting))
	for i, q := range d.waiting {
		out[i] = *q
	}
	return d.version, out
}
