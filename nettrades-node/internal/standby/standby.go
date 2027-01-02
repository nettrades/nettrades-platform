// =============================================================================
// FILE: nettrades-node/internal/standby/standby.go
// PURPOSE:
//
//	A computer that answers for the organisation (#611) keeps the model ready
//	that an administrator named (#939), with nobody at it. So another computer
//	can take its questions as soon as one is switched off.
//
//	WHAT IT DOES. While no model is loaded, it loads that one; when the file isn't
//	here, it gets it from the Coordinator first. After a failure it waits longer
//	each time, up to half an hour.
//
//	THE PERSON COMES FIRST. It never takes the place of a model that they
//	loaded, and does nothing in a pause or while they ask something. When a
//	model went away for any reason (they stopped it, a game needed the memory),
//	it waits Settle before it loads one again.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package standby

import (
	"context"
	"errors"
	"sync"
	"time"
)

const (
	Every    = 5 * time.Second
	Settle   = 10 * time.Minute
	pauseMin = time.Minute
	pauseMax = 30 * time.Minute
)

// What State says. The Coordinator knows these words (STANDBY in
// src/core/node_enrolment.py).
const (
	None        = ""            // no model is named
	Ready       = "ready"       // it is loaded
	Other       = "other"       // the person has loaded another one
	Waiting     = "waiting"     // for the person, or until Settle is over
	Downloading = "downloading" // the file comes from the Coordinator
	Loading     = "loading"
	NoRoom      = "no_room" // not enough free memory
	Failed      = "failed"  // the log of the NODE says why
)

// ErrTaken: another model is loaded meanwhile.
var ErrTaken = errors.New("another model is loaded")

// Keeper keeps the model ready. Its functions are set before Run.
type Keeper struct {
	Want   func() string // the SHA-256 of the model, "" for none
	Free   func() bool   // the person doesn't need the computer's model now
	Loaded func() string // the name of the model that runs, "" for none
	// Digest is the SHA-256 of a model that is here.
	Digest func(ctx context.Context, name string) (string, error)
	// Find is the name of the model with this SHA-256; "" when it isn't here.
	// coming: it is being downloaded.
	Find func(ctx context.Context, sha256 string) (name string, coming bool, err error)
	// Fetch begins to get it from the Coordinator.
	Fetch func(ctx context.Context, sha256 string) error
	// Load loads it when no model runs, or when the one that runs is instead.
	Load func(ctx context.Context, name, instead string) error
	// NoRoom reports whether Load failed for lack of memory.
	NoRoom func(error) bool
	Logf   func(string, ...any)

	mu    sync.Mutex
	state string

	// For look alone.
	want    string
	mine    string        // the model that this loaded
	ran     bool          // a model ran at the last look
	gone    time.Time     // when the last one went away
	next    time.Time     // not before
	pause   time.Duration // after the next failure
	fetched bool          // Fetch has begun
}

// State is one of the words above.
func (k *Keeper) State() string {
	k.mu.Lock()
	defer k.mu.Unlock()
	return k.state
}

func (k *Keeper) is(state string) {
	k.mu.Lock()
	defer k.mu.Unlock()
	k.state = state
}

// Run keeps it ready until ctx ends.
func (k *Keeper) Run(ctx context.Context) {
	tick := time.NewTicker(Every)
	defer tick.Stop()
	for {
		k.look(ctx)
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
		}
	}
}

func (k *Keeper) look(ctx context.Context) {
	now, want := time.Now(), k.Want()
	if want != k.want {
		k.want, k.next, k.pause, k.fetched = want, time.Time{}, 0, false
	}
	loaded := k.Loaded()
	if k.ran && loaded == "" {
		k.gone = now
	}
	k.ran = loaded != ""
	if loaded != k.mine {
		k.mine = ""
	}
	if want == "" {
		k.is(None)
		return
	}
	if loaded != "" {
		sum, err := k.Digest(ctx, loaded)
		if err == nil && sum == want {
			k.next, k.pause = time.Time{}, 0
			k.is(Ready)
			return
		}
		// Only one that was loaded here gives way, when another is named.
		if err != nil || k.mine == "" {
			k.is(Other)
			return
		}
	}
	switch {
	case !k.Free(), loaded == "" && !k.gone.IsZero() && now.Sub(k.gone) < Settle:
		k.is(Waiting)
		return
	case now.Before(k.next): // the last failure is still what there is to say
		return
	}
	name, coming, err := k.Find(ctx, want)
	switch {
	case err != nil:
		k.failed(ctx, err)
	case coming:
		k.fetched = true
		k.is(Downloading)
	case name == "" && k.fetched:
		k.fetched = false
		k.failed(ctx, errors.New("its download has ended without the file"))
	case name == "":
		if err := k.Fetch(ctx, want); err != nil {
			k.failed(ctx, err)
			return
		}
		k.fetched = true
		k.is(Downloading)
	default:
		k.fetched = false
		k.is(Loading)
		if err := k.Load(ctx, name, loaded); errors.Is(err, ErrTaken) {
			k.is(Other)
		} else if err != nil {
			k.failed(ctx, err)
		} else {
			k.mine, k.ran, k.next, k.pause = name, true, time.Time{}, 0
			k.is(Ready)
			k.Logf("%s is ready to answer for the organisation", name)
		}
	}
}

func (k *Keeper) failed(ctx context.Context, err error) {
	if ctx.Err() != nil {
		return
	}
	k.pause = min(max(2*k.pause, pauseMin), pauseMax)
	k.next = time.Now().Add(k.pause)
	if k.NoRoom(err) {
		k.is(NoRoom)
	} else {
		k.is(Failed)
	}
	k.Logf("the model that this computer keeps ready can't be loaded now; tried again in %s: %v", k.pause, err)
}
