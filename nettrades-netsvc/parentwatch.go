// =============================================================================
// FILE: nettrades-netsvc/parentwatch.go
// PURPOSE:
//   --exit-with-parent: stop the daemon when the process that spawned it goes
//   away, even if that process crashed or was killed (kill -9, a closed
//   AppImage, Task Manager). The Launcher starts the daemon with a pipe on its
//   stdin and never writes to it or closes it. The operating system closes
//   that pipe when the Launcher process ends for any reason, so the daemon
//   reads EOF (Linux, macOS) or a broken-pipe error (Windows) and shuts down
//   normally, which also stops llama-server and frees its GPU memory.
//
//   The same crash also closes the pipes on the daemon's stdout and stderr.
//   On Linux and macOS a Go program is killed by SIGPIPE the first time it
//   writes to a closed stdout or stderr, which would stop the daemon before
//   it stops llama-server. survivePipeClose (parentwatch_unix.go) turns that
//   into an ordinary write error, so the orderly shutdown runs to the end.
//
//   This works the same on every OS, unlike Linux's Pdeathsig. It is opt-in:
//   the installed OS service and a daemon started by hand in a terminal do
//   not pass the flag and are not tied to any parent.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package main

import (
	"context"
	"io"
)

// exitWithParent returns a context that is cancelled when ctx is, or when
// reading r ends (EOF or error): the parent that holds the other end of the
// pipe has gone. Anything written to r is discarded.
func exitWithParent(ctx context.Context, r io.Reader, logf func(string, ...any)) (context.Context, context.CancelFunc) {
	ctx, cancel := context.WithCancel(ctx)
	go func() {
		_, err := io.Copy(io.Discard, r)
		if ctx.Err() == nil {
			if err != nil {
				logf("parent process gone (stdin: %v): shutting down", err)
			} else {
				logf("parent process gone (stdin closed): shutting down")
			}
		}
		cancel()
	}()
	return ctx, cancel
}
