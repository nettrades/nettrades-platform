// =============================================================================
// FILE: nettrades-netsvc/parentwatch_unix.go
// PURPOSE:
//   survivePipeClose for Linux and macOS. See parentwatch.go.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

//go:build !windows

package main

import (
	"os/signal"
	"syscall"
)

// survivePipeClose makes a write to a closed stdout or stderr return EPIPE
// instead of killing the process with SIGPIPE. Go already returns EPIPE for
// every other descriptor (sockets included), so this changes nothing else.
func survivePipeClose() { signal.Ignore(syscall.SIGPIPE) }
