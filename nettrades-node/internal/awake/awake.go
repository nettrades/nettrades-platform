// =============================================================================
// FILE: nettrades-node/internal/awake/awake.go
// PURPOSE:
//
//	Keeps the computer awake while the NODE has work: an answer that is being
//	written, or a model that is being downloaded (#173,
//	docs/developer/node-host-safety.md section 8). Without it, a computer that
//	nobody touches goes to sleep in the middle of either.
//
//	  - Only while there is work. Then the computer sleeps as its owner set it.
//	  - Never on battery.
//	  - Never the screen: it goes dark as always.
//	  - Not when the person has turned it off (stay_awake, internal/policy).
//	  - Somebody who closes the lid or chooses "Sleep" decides; Windows and
//	    macOS then sleep at once, and Linux asks first.
//
//	Each system has a way for a program to ask for this (hold_*.go). It ends by
//	itself when the NODE ends, however that happens.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package awake

import (
	"context"
	"sync/atomic"
	"time"
)

// Every is how often Run looks. A computer goes to sleep after minutes, so
// work that is shorter than this needs nothing.
const Every = 5 * time.Second

// Keeper keeps the computer awake while Busy says that there is work. Its
// fields are set before Run.
type Keeper struct {
	Busy   func() bool // whether there is work
	Wanted func() bool // the person's setting
	Logf   func(string, ...any)

	Every     time.Duration                      // 0: the constant above
	OnBattery func() bool                        // nil: what the system says
	Hold      func() (release func(), err error) // nil: the system's way

	holds atomic.Bool
}

// Holds reports whether the computer is kept awake now.
func (k *Keeper) Holds() bool { return k.holds.Load() }

// Run looks until ctx ends, and lets the computer sleep then.
func (k *Keeper) Run(ctx context.Context) {
	every, hold, onBattery := k.Every, k.Hold, k.OnBattery
	if every <= 0 {
		every = Every
	}
	if hold == nil {
		hold = systemHold
	}
	if onBattery == nil {
		onBattery = systemOnBattery
	}
	var release func()
	let := func() {
		if release != nil {
			release()
			release = nil
			k.holds.Store(false)
		}
	}
	defer let()
	said := ""
	tick := time.NewTicker(every)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
		}
		switch needed := k.Busy() && k.Wanted() && !onBattery(); {
		case !needed:
			let()
		case release == nil:
			got, err := hold()
			if err != nil {
				// It is tried again; the same reason is said once.
				if said != err.Error() {
					said = err.Error()
					k.Logf("WARNING: this computer can go to sleep while the NODE works: %v", err)
				}
				continue
			}
			release, said = got, ""
			k.holds.Store(true)
		}
	}
}
