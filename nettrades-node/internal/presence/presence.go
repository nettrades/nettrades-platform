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
//	Idle time isn't looked at yet: who reads for ten minutes without touching
//	the mouse is still there.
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
)

// Watch asks the system, every fresh at most. The zero value is ready.
type Watch struct {
	// Look asks the system; nil is this computer's. Tests have their own.
	Look func(context.Context) (somebody bool, err error)
	// Now is time.Now; tests have their own.
	Now func() time.Time

	mu       sync.Mutex
	asked    time.Time
	somebody bool
}

// Somebody reports whether somebody is at the computer, or might be.
func (w *Watch) Somebody(ctx context.Context) bool {
	w.mu.Lock()
	defer w.mu.Unlock()
	now := time.Now
	if w.Now != nil {
		now = w.Now
	}
	if !w.asked.IsZero() && now().Sub(w.asked) < fresh {
		return w.somebody
	}
	look := w.Look
	if look == nil {
		look = atThisComputer
	}
	ctx, cancel := context.WithTimeout(ctx, takes)
	defer cancel()
	somebody, err := look(ctx)
	w.asked, w.somebody = now(), somebody || err != nil
	return w.somebody
}
