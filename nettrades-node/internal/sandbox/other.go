// =============================================================================
// FILE: nettrades-node/internal/sandbox/other.go
// PURPOSE:
//   Windows and macOS: the engine sandbox is not built yet (their own issues,
//   split from #190). The level is "unavailable", Wrap changes nothing, and
//   the sandbox-exec subcommand refuses to run.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

//go:build !linux

package sandbox

import (
	"errors"
	"os/exec"
)

// ABI is 0: there is no Landlock here.
func ABI() int { return 0 }

// Detect is the level this computer gives the engine.
func Detect(enabled bool) Level { return LevelFor(0, enabled) }

// Main refuses: sandbox-exec exists only on Linux.
func Main([]string) error { return errors.New("sandbox-exec: only available on Linux") }

// Wrap leaves cmd as it is.
func Wrap(*exec.Cmd, string, Policy) {}

// EnginePolicy is empty: nothing applies it.
func EnginePolicy(string, string, string) Policy { return Policy{} }

// AlonePolicy is empty here.
func AlonePolicy() Policy { return Policy{} }
