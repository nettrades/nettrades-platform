// =============================================================================
// FILE: nettrades-netsvc/main.go
// PURPOSE:
//   Entry point of the NETTRADES Node daemon ("nettrades-node"), a single
//   static Go binary for linux/amd64, linux/arm64, darwin/arm64 and
//   windows/amd64 (issue #70, ADR-030).
//
//   The Launcher spawns this binary; this binary spawns llama-server. There is
//   no Python, Docker or WSL on a Node. The daemon:
//     - supervises llama-server (internal/supervisor, internal/engine);
//     - reports GPU / VRAM telemetry (internal/gpu);
//     - serves a loopback-only, token-protected HTTP API for the Launcher
//       (internal/api);
//     - registers itself as an OS service (systemd user unit, launchd agent,
//       Windows service);
//     - on Windows, manages the WireGuard tunnel (wireguard_windows.go).
//   It does NOT run LangGraph, connectors, the admin console or fine-tuning
//   (ADR-030, "What Go must not do").
//
// USAGE:
//   nettrades-netsvc run [flags]        run in the foreground (what the Launcher does)
//   nettrades-netsvc enrol --coordinator URL   join a Coordinator (#181)
//   nettrades-netsvc firewall show|apply|remove  GPU worker firewall rule (#196)
//   nettrades-netsvc install [flags]    register the OS service
//   nettrades-netsvc uninstall          remove the OS service
//   nettrades-netsvc version
//   (Windows also: start, stop)
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
// Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
// upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
// THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
// Distributed WITHOUT ANY WARRANTY.
//
// =============================================================================

package main

import (
	"fmt"
	"os"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/sandbox"
)

// Version is stamped at build time: -ldflags "-X main.Version=1.2.3".
var Version = "dev"

func main() { os.Exit(realMain(os.Args[1:])) }

func realMain(args []string) int {
	// Windows-only entry points (WireGuard tunnel service, SCM) come first.
	if handled, code := platformMain(args); handled {
		return code
	}
	cmd := "run"
	if len(args) > 0 {
		cmd, args = args[0], args[1:]
	}
	switch cmd {
	case "run":
		return runCmd(args)
	case "version":
		fmt.Println(Version)
		return 0
	case "firewall":
		return firewallCmd(args, os.Stdout)
	case "enrol":
		return enrolCmd(args, os.Stdin, os.Stdout)
	case "install", "uninstall":
		return serviceCmd(cmd, args)
	case sandbox.Command:
		// Hidden: how the daemon starts the engine with reduced rights
		// (#190). It returns only if the engine could not be started.
		fmt.Fprintln(os.Stderr, sandbox.Main(args))
		return 70
	default:
		if code, ok := platformCmd(cmd, args); ok {
			return code
		}
		fmt.Fprintf(os.Stderr, "unknown command %q (run | enrol | firewall | install | uninstall | version)\n", cmd)
		return 2
	}
}
