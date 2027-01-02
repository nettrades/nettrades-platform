// =============================================================================
// FILE: nettrades-node/internal/giveback/giveback.go
// PURPOSE:
//
//	Gives the memory of the loaded model back to the computer (#173,
//	docs/developer/node-host-safety.md sections 5.1 and 10):
//	  - when no request has come for a time that the person chooses (an hour
//	    at first, or never);
//	  - when another program needs the memory of the GPU: less than 256 MiB of
//	    it is free. A model never takes that much itself, because the daemon
//	    leaves a reserve when it loads one (internal/hostsafety);
//	  - when the graphics card stays too hot while answers are written (heat.go).
//	The next request loads the model again.
//
//	Every request goes through Begin. So a model is never stopped for want of
//	requests while one is on its way, and a request that comes while a model
//	is being stopped waits until that is done.
//
//	When a request came is kept in memory only, as one time, and is in no
//	answer and in no log (section 3 of the design).
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package giveback

import (
	"context"
	"strconv"
	"sync"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

const (
	// Every is how often Run looks.
	Every = 5 * time.Second
	// Drain is how long answers that are being written may go on when another
	// program needs the memory.
	Drain = 15 * time.Second
	// MinFreeMiB: with less free memory on a GPU, another program needs it.
	MinFreeMiB = 256
	// looksShort: so many looks in a row have to find too little memory. A
	// program that starts can take a lot of it for a moment only.
	looksShort = 2
	// AfterInPause: a model that the person started during a pause is stopped so
	// long after its last answer.
	AfterInPause = time.Minute
	// slept: looks so much further apart than Every mean that the computer slept.
	slept = 30 * time.Second
	// CheckTakes is how long a model may take for one word after that.
	CheckTakes = 30 * time.Second
)

// Why a model was stopped.
const (
	NotUsed      = "not_used"
	MemoryNeeded = "memory_needed"
	Paused       = "paused"
	AfterSleep   = "after_sleep"
	Hot          = "too_hot"
)

// Watch stops the loaded model when its time has come. Its functions are set
// before the first use; the rest is its own.
type Watch struct {
	Loaded func() string // the model that runs, "" for none
	Unload func(context.Context) error
	After  func() time.Duration // without a request; 0: never
	// GPUs finds the free memory. nil: the memory isn't watched.
	GPUs func(context.Context) gpu.Result
	// Heat finds the temperatures of the graphics cards, and Limit is the
	// highest one in °C. nil: the temperature isn't watched.
	Heat  func(context.Context) gpu.Result
	Limit func() int
	// Paused: the person wants the computer for something else. nil: never.
	Paused func() bool
	// Check asks the model that runs for one word. nil: it isn't asked.
	Check func(context.Context) error
	Logf  func(string, ...any)

	Every, Drain time.Duration    // 0: the constants above
	Now          func() time.Time // nil: time.Now

	mu       sync.Mutex
	running  int           // requests on their way
	last     time.Time     // when the last one ended
	stopping chan struct{} // not nil while a model is being stopped
	why      string
	model    string // the one that was stopped
	hot      *Heat  // not nil while the card is too hot
	hotSince time.Time

	// Of the model that runs, for look alone.
	seen  string
	roomy map[string]bool // the GPUs that had enough free memory since it was loaded
	short int             // looks in a row that found too little memory
	looks int             // looks in a row that found another heat than before
	pause bool            // the last look found a pause
	ended time.Time       // when the last look ended
	woke  bool            // the computer slept since the model was asked
}

func (w *Watch) now() time.Time {
	if w.Now != nil {
		return w.Now()
	}
	return time.Now()
}

// Begin is called for each request, before its model is loaded, and done when
// it has ended. model is the one that was stopped here since the last request,
// for a request that names none. While the graphics card is too hot nothing is
// begun, and the error is a *TooHotError.
func (w *Watch) Begin(ctx context.Context) (model string, done func(), err error) {
	w.mu.Lock()
	for w.stopping != nil {
		stopped := w.stopping
		w.mu.Unlock()
		select {
		case <-stopped:
		case <-ctx.Done():
			return "", nil, ctx.Err()
		}
		w.mu.Lock()
	}
	defer w.mu.Unlock()
	if w.hot != nil {
		return "", nil, &TooHotError{*w.hot}
	}
	w.running++
	model = w.model
	w.why, w.model = "", ""
	var once sync.Once
	return model, func() {
		once.Do(func() {
			w.mu.Lock()
			defer w.mu.Unlock()
			w.running--
			w.last = w.now()
		})
	}, nil
}

// Why says why no model runs now: NotUsed, MemoryNeeded, Paused, AfterSleep, Hot, or "" when one runs
// or nothing was stopped here.
func (w *Watch) Why() string {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.why
}

// Run looks until ctx ends.
func (w *Watch) Run(ctx context.Context) {
	every := w.Every
	if every <= 0 {
		every = Every
	}
	tick := time.NewTicker(every)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
			w.look(ctx)
		}
	}
}

// look stops the model if its time has come.
func (w *Watch) look(ctx context.Context) {
	every := w.Every
	if every <= 0 {
		every = Every
	}
	// By the clock on the wall: the other one may stand still during sleep. A
	// clock that somebody sets costs one check, and nothing else.
	if !w.ended.IsZero() && w.now().Round(0).Sub(w.ended) > every+slept {
		w.woke = true
	}
	defer func() { w.ended = w.now().Round(0) }()
	loaded := w.Loaded()
	if loaded != w.seen {
		w.seen, w.roomy, w.short = loaded, map[string]bool{}, 0
	}
	over := w.feel(ctx, loaded)
	paused := w.Paused != nil && w.Paused()
	begins := paused && !w.pause
	w.pause = paused
	if loaded == "" {
		w.woke = false
		return
	}
	if begins {
		w.stop(ctx, Paused)
		return
	}
	if over {
		w.stop(ctx, Hot)
		return
	}
	if w.memoryNeeded(ctx) {
		w.stop(ctx, MemoryNeeded)
		return
	}
	if w.woke && w.broken(ctx) {
		return
	}
	why, after := NotUsed, w.After()
	if paused {
		why, after = Paused, AfterInPause
	}
	if after > 0 {
		w.mu.Lock()
		if w.last.IsZero() {
			w.last = w.now() // a model that runs, and no request yet
		}
		unused := w.running == 0 && w.now().Sub(w.last) >= after
		w.mu.Unlock()
		if unused {
			w.stopUnused(ctx, why)
		}
	}
}

// memoryNeeded reports whether another program has taken the memory of a GPU
// since the model was loaded. A GPU that was full before is left out: the model
// was loaded beside that program, and stopping it would only load it again.
func (w *Watch) memoryNeeded(ctx context.Context) bool {
	if w.GPUs == nil {
		return false
	}
	taken := false
	for _, g := range w.GPUs(ctx).GPUs {
		if g.Unified || g.VRAMFreeMiB < 0 {
			continue // no memory of its own, or its driver doesn't say
		}
		id := g.Vendor + strconv.Itoa(g.Index)
		if g.VRAMFreeMiB >= MinFreeMiB {
			w.roomy[id] = true
		} else if w.roomy[id] {
			taken = true
		}
	}
	if !taken {
		w.short = 0
		return false
	}
	w.short++
	return w.short >= looksShort
}

// stop stops the model. New requests wait meanwhile, and the answers that are
// being written get w.Drain to end. stopUnused does it only if there is still
// no request.
func (w *Watch) stop(ctx context.Context, why string) { w.end(ctx, why, false) }

func (w *Watch) stopUnused(ctx context.Context, why string) { w.end(ctx, why, true) }

// hold lets new requests wait until release. With unused, only when there is
// no request; else release is nil.
func (w *Watch) hold(unused bool) (release func()) {
	w.mu.Lock()
	defer w.mu.Unlock()
	if unused && w.running > 0 {
		return nil
	}
	stopped := make(chan struct{})
	w.stopping = stopped
	return func() {
		w.mu.Lock()
		w.stopping = nil
		w.mu.Unlock()
		close(stopped)
	}
}

// broken asks the model for a word after the computer slept, because some
// drivers lose what was on the GPU. A model that doesn't answer is stopped, and
// the next request loads it again. While a request is on its way it is asked
// later.
func (w *Watch) broken(ctx context.Context) bool {
	if w.Check == nil {
		w.woke = false
		return false
	}
	release := w.hold(true)
	if release == nil {
		return false
	}
	defer release()
	w.woke = false
	asked, cancel := context.WithTimeout(ctx, CheckTakes)
	defer cancel()
	err := w.Check(asked)
	if err == nil || ctx.Err() != nil {
		return false
	}
	w.Logf("stopping %s: it doesn't answer after the computer slept: %v", w.Loaded(), err)
	w.unload(ctx, AfterSleep)
	return true
}

func (w *Watch) end(ctx context.Context, why string, unused bool) {
	release := w.hold(unused)
	if release == nil {
		return
	}
	defer release()

	drain := w.Drain
	if drain <= 0 {
		drain = Drain
	}
	for end := time.Now().Add(drain); w.Busy() && time.Now().Before(end); {
		select {
		case <-ctx.Done():
			return
		case <-time.After(50 * time.Millisecond):
		}
	}
	w.unload(ctx, why)
}

func (w *Watch) unload(ctx context.Context, why string) {
	model := w.Loaded()
	if model == "" {
		return
	}
	if why == MemoryNeeded {
		w.Logf("stopping %s: another program needs the memory of the GPU", model)
	}
	if why == Hot {
		w.Logf("stopping %s: the graphics card is still too hot, and an answer didn't end", model)
	}
	if err := w.Unload(ctx); err != nil {
		if ctx.Err() == nil {
			w.Logf("WARNING: %s could not be stopped, and is tried again: %v", model, err)
		}
		return
	}
	w.mu.Lock()
	w.why, w.model = why, model
	w.mu.Unlock()
}

// Busy reports whether a request is on its way.
func (w *Watch) Busy() bool { return w.Running() > 0 }

// Running is how many requests are on their way: the person's, those of
// programs, and those of others in the organisation.
func (w *Watch) Running() int {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.running
}
