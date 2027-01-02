// =============================================================================
// FILE: nettrades-node/internal/turns/turns.go
// PURPOSE:
//
//	Whose turn it is at the model (#296). The engine answers a few requests
//	beside each other and lets the others wait in the order they came. It
//	doesn't know who asks, and there is one model at a time. So without this
//	  - a program that sends a hundred requests lets everybody else wait;
//	  - a program that asks another model ends the answers that are being
//	    written, the person's too.
//
//	THE RULES
//	  1. The person at the computer comes first. Programs use all places but one,
//	     so the person never waits for a program that uses the same model.
//	  2. Programs take turns: one request of each, and then the next of each.
//	  3. Another model waits until the answers that are being written have ended.
//	     Requests for the model that is there go on meanwhile, but only for
//	     PatienceForModel: then no new one begins, so that the other has its turn.
//	  4. When the person asks another model, no program begins any more, and after
//	     Grace the person has it, as when they pause the NODE.
//	  5. A program has MostWaiting requests that wait at most. More are refused at
//	     once, which its own library understands as "try again later".
//
//	Nothing is written down: who waits is in memory only, in no log and in no
//	answer.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

// Package turns decides which request goes to the model next.
package turns

import (
	"context"
	"errors"
	"slices"
	"sync"
	"time"
)

const (
	// Places is how many answers the engine writes beside each other
	// (llama-server's own number).
	Places = 4
	// MostWaiting is how many requests of one program wait at most.
	MostWaiting = 32
	// PatienceForModel is how long requests for the model that is there may go
	// before one for another model that came earlier.
	PatienceForModel = 30 * time.Second
	// Grace is how long answers may still be written when the person wants
	// another model.
	Grace = 15 * time.Second
)

// Person is who asks from the Launcher.
const Person = ""

// ErrTooMany: this program has too many requests that wait.
var ErrTooMany = errors.New("too many requests of this application wait already. Try again when some of them are answered")

type request struct {
	who   string
	model string
	since time.Time
	ready chan struct{} // closed when it is its turn
}

// Desk gives the turns. The zero value is ready.
type Desk struct {
	// Now is time.Now; tests have their own.
	Now func() time.Time

	mu       sync.Mutex
	model    string // of the answers that are being written, or the last one
	persons  int    // answers that are being written for the person
	programs int    // and for programs
	waiting  []*request
	last     map[string]uint64 // when each program that waits or runs had its last turn
	runs     map[string]int    // how many answers it has now
	turn     uint64
	timer    *time.Timer
}

func (d *Desk) now() time.Time {
	if d.Now != nil {
		return d.Now()
	}
	return time.Now()
}

// Take waits until it is the turn of this request. done must be called when the
// answer has ended. An error is ErrTooMany, or that of ctx.
func (d *Desk) Take(ctx context.Context, who, model string) (done func(), err error) {
	d.mu.Lock()
	if who != Person {
		n := 0
		for _, r := range d.waiting {
			if r.who == who {
				n++
			}
		}
		if n >= MostWaiting {
			d.mu.Unlock()
			return nil, ErrTooMany
		}
	}
	r := &request{who: who, model: model, since: d.now(), ready: make(chan struct{})}
	d.waiting = append(d.waiting, r)
	d.next()
	d.mu.Unlock()

	select {
	case <-r.ready:
	case <-ctx.Done():
		d.mu.Lock()
		if i := slices.Index(d.waiting, r); i >= 0 {
			d.waiting = slices.Delete(d.waiting, i, i+1)
			d.forget(who)
			d.next() // another may have waited for this one
			d.mu.Unlock()
		} else { // it got its turn in the same moment
			d.mu.Unlock()
			d.end(who)
		}
		return nil, ctx.Err()
	}
	var once sync.Once
	return func() { once.Do(func() { d.end(who) }) }, nil
}

func (d *Desk) end(who string) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if who == Person {
		d.persons--
	} else {
		d.programs--
		d.runs[who]--
		d.forget(who)
	}
	d.next()
}

// forget drops what is known of a program that neither waits nor runs.
func (d *Desk) forget(who string) {
	if who == Person || d.runs[who] > 0 || slices.ContainsFunc(d.waiting, func(r *request) bool { return r.who == who }) {
		return
	}
	delete(d.runs, who)
	delete(d.last, who)
}

// next gives turns as long as somebody can have one.
func (d *Desk) next() {
	if d.timer != nil {
		d.timer.Stop()
		d.timer = nil
	}
	for {
		r, look := d.choose()
		if r == nil {
			if look > 0 {
				d.timer = time.AfterFunc(look, func() {
					d.mu.Lock()
					defer d.mu.Unlock()
					d.next()
				})
			}
			return
		}
		d.waiting = slices.Delete(d.waiting, slices.Index(d.waiting, r), slices.Index(d.waiting, r)+1)
		d.model = r.model
		if r.who == Person {
			d.persons++
		} else {
			if d.last == nil {
				d.last, d.runs = map[string]uint64{}, map[string]int{}
			}
			d.programs++
			d.turn++
			d.last[r.who], d.runs[r.who] = d.turn, d.runs[r.who]+1
		}
		close(r.ready)
	}
}

// choose is the request whose turn it is now, or nil. look is when to ask again,
// if that depends on time alone.
func (d *Desk) choose() (_ *request, look time.Duration) {
	free := d.persons+d.programs == 0
	// Rules 1 and 4.
	for _, r := range d.waiting {
		if r.who != Person {
			continue
		}
		if free || r.model == d.model {
			return r, 0
		}
		if left := Grace - d.now().Sub(r.since); left > 0 {
			return nil, left
		}
		return r, 0
	}
	if d.programs >= Places-1 {
		return nil, 0
	}
	// Rule 3: the first one that has waited too long for another model. waiting
	// is in the order they came.
	for _, r := range d.waiting {
		if r.model == d.model || d.now().Sub(r.since) < PatienceForModel {
			continue
		}
		if free {
			return r, 0
		}
		return nil, 0
	}
	// Rule 2: of the programs that can go on, the one whose last turn is the
	// longest ago. While nobody is at the model, those for the one that is loaded
	// go first: changing it takes time.
	var best *request
	for _, want := range []bool{true, false} {
		for _, r := range d.waiting {
			if (r.model == d.model) == want && (best == nil || d.last[r.who] < d.last[best.who]) {
				best = r
			}
		}
		if best != nil || !free {
			return best, 0
		}
	}
	return nil, 0
}
