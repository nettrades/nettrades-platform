//go:build !linux && !windows

// =============================================================================
// FILE: nettrades-node/internal/presence/presence_other.go
// PURPOSE:
//
//	macOS: not asked yet, so somebody is there.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package presence

import "context"

func atThisComputer(context.Context) (State, error) { return State{Somebody: true}, nil }

// AtTheScreen: the system says itself how long nobody touched anything.
func AtTheScreen(int) bool { return false }
