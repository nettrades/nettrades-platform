// =============================================================================
// FILE: nettrades-node/internal/giveback/heat.go
// PURPOSE:
//
//	The temperature limit of the graphics card (#173,
//	docs/developer/node-host-safety.md section 7). Above the limit this
//	computer takes no new question, from nobody. It begins again by itself when
//	the card is 10 °C cooler, so that it doesn't go on and off all the time.
//
//	Answers that are being written may end, within FinishHot. The card protects
//	itself meanwhile, as it always does. A model that has nothing to do
//	makes no heat worth speaking of, so it stays loaded.
//
//	The temperature is read only while a model is loaded or the card is too
//	hot. Asking a card for it wakes it up, which costs a laptop its battery.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package giveback

import (
	"context"
	"fmt"
	"time"
)

const (
	// CoolerBy is how much cooler than the limit the card has to be until
	// there are answers again.
	CoolerBy = 10
	// FinishHot is how long answers may go on when the card is too hot. After
	// that, they have Drain, and then the model is stopped.
	FinishHot = 2 * time.Minute
	// looksHot: so many looks in a row have to find the same. A single reading
	// may be a peak, or fail.
	looksHot = 2
)

// Heat is a card that is too hot, in °C.
type Heat struct {
	Degrees int `json:"degrees"`
	Limit   int `json:"limit"`
}

// TooHotError is why a request isn't begun.
type TooHotError struct{ Heat }

func (e *TooHotError) Error() string {
	return fmt.Sprintf("the graphics card of this computer is too hot (%d °C; the limit is %d °C). NETTRADES answers again by itself when it is at %d °C. If this happens often, clean the fans and give the computer more air",
		e.Degrees, e.Limit, e.Limit-CoolerBy)
}

// TooHot is the heat while the card is too hot, else nil.
func (w *Watch) TooHot() *Heat {
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.hot == nil {
		return nil
	}
	h := *w.hot
	return &h
}

// feel reads the temperature, and reports whether the answers that are being
// written have had their time.
func (w *Watch) feel(ctx context.Context, loaded string) (over bool) {
	if w.Heat == nil || (loaded == "" && w.TooHot() == nil) {
		w.looks = 0
		return false
	}
	hottest := 0 // not known: a driver that doesn't say reports -1
	for _, g := range w.Heat(ctx).GPUs {
		hottest = max(hottest, int(g.TempC))
	}
	limit := w.Limit()

	w.mu.Lock()
	defer w.mu.Unlock()
	if w.hot == nil {
		if hottest <= limit {
			w.looks = 0
			return false
		}
		if w.looks++; w.looks < looksHot {
			return false
		}
		w.looks, w.hot, w.hotSince = 0, &Heat{hottest, limit}, w.now()
		w.Logf("the graphics card is too hot (%d °C, the limit is %d °C): no new questions until it is at %d °C", hottest, limit, limit-CoolerBy)
		return false
	}
	// A card that stops telling its temperature counts as cool after the same
	// number of looks. Else the computer would never answer again.
	if hottest == 0 {
		w.looks++
	} else {
		w.looks, w.hot = 0, &Heat{hottest, limit}
	}
	if w.looks >= looksHot || (hottest > 0 && hottest <= limit-CoolerBy) {
		w.looks, w.hot = 0, nil
		w.Logf("the graphics card is cool enough again")
		return false
	}
	return w.running > 0 && w.now().Sub(w.hotSince) >= FinishHot
}
