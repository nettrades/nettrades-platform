// =============================================================================
// FILE: nettrades-node/internal/policy/pause.go
// PURPOSE:
//
//	Pause (#173, docs/developer/node-host-safety.md section 5): the person at
//	the computer wants it for something else, such as a game. The model that
//	is loaded is stopped, other programs are refused, and the Coordinator
//	sends no new work. No organisation can take this away.
//
//	A pause has an end, so that a forgotten one doesn't last for ever, or it
//	lasts until the person ends it. It is kept when the NODE starts again.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package policy

import (
	"errors"
	"time"
)

// UntilResumed is a pause that only the person ends.
const UntilResumed = "resumed"

func checkPause(until string) error {
	if until == "" || until == UntilResumed {
		return nil
	}
	if _, err := time.Parse(time.RFC3339, until); err != nil {
		return errors.New(`paused_until is a time such as 2026-12-31T06:00:00+01:00, "resumed" or null`)
	}
	return nil
}

// pausedUntil is the end of the pause that counts now, "" for none.
func pausedUntil(local Settings, now time.Time) string {
	if local.PausedUntil == "" || local.PausedUntil == UntilResumed {
		return local.PausedUntil
	}
	if end, err := time.Parse(time.RFC3339, local.PausedUntil); err != nil || !now.Before(end) {
		return ""
	}
	return local.PausedUntil
}
