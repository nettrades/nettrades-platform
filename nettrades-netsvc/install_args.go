package main

// =============================================================================
// install_args.go — check the flags `install` writes into the service
// =============================================================================
// `nettrades-node install [run flags]` puts the run flags into the service's
// command line (the systemd unit's ExecStart, the LaunchAgent's arguments).
// installRunArgs checks them first, so a mistake is refused while the
// operator is still at the terminal instead of becoming a service that fails
// and restarts every few seconds. For the worker role (#181) it also pins the
// rpc-server copied with the bundle, as stableInstall does for llama-server.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

import (
	"fmt"
	"net/netip"
	"path/filepath"
	"runtime"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/rpcfw"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/worker"
)

// installRunArgs checks the run flags given to `install` and returns the
// flags the service should run with. bin is the stable bundle directory;
// exists reports whether a file is there (a parameter so tests need no files).
func installRunArgs(bin string, extra []string, exists func(string) bool) ([]string, error) {
	o, given, err := parseRunFlags(extra)
	if err != nil {
		return nil, err
	}
	// These two only make sense when something else starts the daemon: the
	// Launcher (--exit-with-parent) or the Windows service manager (--service).
	for _, f := range []string{"exit-with-parent", "service"} {
		if given[f] {
			return nil, fmt.Errorf("--%s is set by whatever starts the daemon, not by install", f)
		}
	}
	if o.Role != "worker" {
		// rpc-server flags on a node would be ignored silently; say so now.
		for _, f := range []string{"rpc-host", "rpc-port", "rpc-bin", "rpc-account", "rpc-allow", "drain-seconds"} {
			if given[f] {
				return nil, fmt.Errorf("--%s needs --role worker", f)
			}
		}
		return extra, nil
	}
	// The same checks the worker makes at startup: one IP address, never
	// every interface, and room for the ports. No GPUs are needed for this.
	if _, err := worker.Plan(worker.Config{Bin: "rpc-server", Host: o.RPCHost, BasePort: o.RPCPort}); err != nil {
		return nil, err
	}
	// #196: private (LAN or WireGuard) addresses only, as startWorkers
	// requires; the firewall rule itself is checked when the worker starts.
	if err := rpcfw.CheckPrivate("rpc-server", netip.MustParseAddr(o.RPCHost)); err != nil {
		return nil, err
	}
	if o.RPCAllow != "" {
		a, err := netip.ParseAddr(o.RPCAllow)
		if err != nil {
			return nil, fmt.Errorf("--rpc-allow %q must be the Coordinator's IP address", o.RPCAllow)
		}
		if err := rpcfw.CheckPrivate("Coordinator", a); err != nil {
			return nil, err
		}
	}
	out := append([]string(nil), extra...)
	if !given["rpc-bin"] {
		name := "rpc-server"
		if runtime.GOOS == "windows" {
			name += ".exe"
		}
		p := filepath.Join(bin, name)
		if !exists(p) {
			return nil, fmt.Errorf("the bundle has no rpc-server; install one and pass --rpc-bin with its full path")
		}
		out = append(out, "--rpc-bin", p)
	}
	return out, nil
}
