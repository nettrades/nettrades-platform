// =============================================================================
// FILE: nettrades-node/internal/presence/presence.go
// PURPOSE:
//
//	Whether somebody is at this computer now (#173, #944): signed in at its own
//	screen, and the screen isn't locked. A computer that nobody uses may do more
//	for others (docs/developer/node-host-safety.md sections 4 and 5).
//
//	THE RULES
//	  1. A doubt counts as somebody. What can't be read, and a system that this
//	     package doesn't know, never makes a computer look free.
//	  2. Only the computer's own screen counts. A session over the network (SSH,
//	     Remote Desktop) doesn't use its graphics card for a desktop.
//	  3. It is asked, used for one decision and forgotten. The answer is in no
//	     log, in no file and never sent to the Coordinator: NETTRADES records
//	     nobody's working hours. No names are read.
//
//	Who walks away without locking the screen counts as gone after a time
//	without keyboard and mouse, which the person chooses (15 minutes at first:
//	who reads for ten minutes is still there). Not while a program keeps the
//	screen on, as a video call or a film does.
//
//	Windows doesn't tell a service when a key was pressed last. The Launcher,
//	which runs at the person's screen, reports it (Report).
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

// Package presence says whether somebody is at this computer.
package presence

import (
	"context"
	"sync"
	"time"
)

const (
	// fresh is how long an answer is used. Who comes back has their computer
	// for themselves after that time.
	fresh = 2 * time.Second
	// takes is how long the system may take to answer.
	takes = 3 * time.Second
	// DefaultAway is the time without keyboard and mouse until nobody is there.
	DefaultAway = 15 * time.Minute
	// reportCounts is how long a report of the Launcher counts. It sends one
	// every ten seconds while nobody touches anything (launcher/main/idle.js).
	reportCounts = 25 * time.Second
)

// State is what a system says about its own screen.
type State struct {
	Somebody bool          // signed in, and not locked
	Idle     time.Duration // at least so long without keyboard and mouse; 0: not known
	KeptOn   bool          // a program keeps the screen on, or it isn't known
}

// Watch asks the system, every fresh at most. The zero value is ready.
type Watch struct {
	// Look asks the system; nil is this computer's. Tests have their own.
	Look func(context.Context) (State, error)
	// Away is the time without keyboard and mouse that counts. nil: DefaultAway.
	Away func() time.Duration
	// Now is time.Now; tests have their own.
	Now func() time.Time

	mu       sync.Mutex
	asked    time.Time
	somebody bool
	reported time.Time     // when the Launcher reported last
	idle     time.Duration // and what
}

// Report is the time without keyboard and mouse that the Launcher found at the
// computer's own screen. It is kept until the next one and for reportCounts at
// most. Whoever is back is seen at once.
func (w *Watch) Report(idle time.Duration) {
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.idle > idle {
		w.asked = time.Time{}
	}
	w.reported, w.idle = w.now(), idle
}

func (w *Watch) now() time.Time {
	if w.Now != nil {
		return w.Now()
	}
	return time.Now()
}

// Somebody reports whether somebody is at the computer, or might be.
func (w *Watch) Somebody(ctx context.Context) bool {
	w.mu.Lock()
	defer w.mu.Unlock()
	if !w.asked.IsZero() && w.now().Sub(w.asked) < fresh {
		return w.somebody
	}
	look := w.Look
	if look == nil {
		look = atThisComputer
	}
	ctx, cancel := context.WithTimeout(ctx, takes)
	defer cancel()
	s, err := look(ctx)
	if !w.reported.IsZero() && w.now().Sub(w.reported) < reportCounts {
		s.Idle = max(s.Idle, w.idle)
	}
	away := DefaultAway
	if w.Away != nil {
		away = w.Away()
	}
	gone := !s.Somebody || (s.Idle >= away && !s.KeptOn)
	w.asked, w.somebody = w.now(), err != nil || !gone
	return w.somebody
}
