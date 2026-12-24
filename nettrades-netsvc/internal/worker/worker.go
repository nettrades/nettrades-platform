// =============================================================================
// FILE: nettrades-netsvc/internal/worker/worker.go
// PURPOSE:
//
//	The GPU worker role of the NODE daemon (issue #181, proposed ADR-047):
//	llama.cpp's rpc-server, one process per GPU, so a Coordinator can split
//	a model across GPU workers. It replaces the rpc-server part of the
//	retired Python GPU worker agent, with the same rules:
//
//	- rpc-server has no authentication or encryption, so it listens only on
//	  one specific address (the WireGuard or LAN address), never on every
//	  interface: Plan refuses 0.0.0.0, ::, host names and multicast.
//	- One process per GPU, pinned with CUDA_VISIBLE_DEVICES (NVIDIA) or
//	  HIP_VISIBLE_DEVICES (AMD); ports BasePort, BasePort+1, ... Other GPUs
//	  (Intel, Apple) share one process; no GPU means one CPU process.
//	- No memory flag: rpc-server's --mem takes megabytes in some llama.cpp
//	  builds and a fraction in others, and an unknown option makes it exit
//	  and restart forever. The GPU memory reserve works through the
//	  heartbeat instead: ReportedVRAM keeps each GPU's reserve back
//	  (internal/hostsafety), and the Coordinator splits layers by what is
//	  reported.
//	- On Linux, when the daemon runs as root, rpc-server runs under its own
//	  account (AccountFor, as install-spoke.sh sets up since #163). If that
//	  account doesn't exist, rpc-server isn't started at all.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package worker

import (
	"errors"
	"fmt"
	"net"
	"net/netip"
	"strconv"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/hostsafety"
)

// DefaultBasePort is the first rpc-server port, as in install-spoke.sh.
const DefaultBasePort = 50052

// DefaultAccount is the account rpc-server runs under on Linux.
const DefaultAccount = "nettrades-rpc"

// Config is what Plan needs.
type Config struct {
	Bin      string     // rpc-server binary
	Host     string     // the one address to listen on
	BasePort int        // first port
	GPUs     []gpu.Info // detected GPUs
}

// Proc is one planned rpc-server process.
type Proc struct {
	Args   []string // after the binary
	Env    []string // added to the daemon's environment
	Port   int
	Device string // for logs and status: "nvidia:0 <name>", or "cpu"
}

// Plan decides the rpc-server processes for the GPUs in c.
func Plan(c Config) ([]Proc, error) {
	if c.Bin == "" {
		return nil, errors.New("worker: no rpc-server binary")
	}
	host, err := checkHost(c.Host)
	if err != nil {
		return nil, err
	}
	type dev struct{ env, label string }
	var devs []dev
	shared := false
	for _, g := range c.GPUs {
		label := fmt.Sprintf("%s:%d %s", g.Vendor, g.Index, g.Name)
		switch g.Vendor {
		case "nvidia":
			devs = append(devs, dev{"CUDA_VISIBLE_DEVICES=" + strconv.Itoa(g.Index), label})
		case "amd":
			devs = append(devs, dev{"HIP_VISIBLE_DEVICES=" + strconv.Itoa(g.Index), label})
		default:
			if !shared { // Intel, Apple: one process sees them all
				devs = append(devs, dev{"", g.Vendor})
				shared = true
			}
		}
	}
	if len(devs) == 0 {
		devs = append(devs, dev{"", "cpu"})
	}
	if c.BasePort < 1024 || c.BasePort+len(devs)-1 > 65534 {
		return nil, fmt.Errorf("worker: base port %d can't hold %d rpc-server ports (1024 to 65534)", c.BasePort, len(devs))
	}
	procs := make([]Proc, 0, len(devs))
	for i, d := range devs {
		p := Proc{Args: []string{"-H", host, "-p", strconv.Itoa(c.BasePort + i)}, Port: c.BasePort + i, Device: d.label}
		if d.env != "" {
			p.Env = []string{d.env}
		}
		procs = append(procs, p)
	}
	return procs, nil
}

// checkHost accepts one specific IP address: never every interface, never
// a name (which could resolve to anything later).
func checkHost(h string) (string, error) {
	ip, err := netip.ParseAddr(h)
	if err != nil {
		return "", fmt.Errorf("worker: rpc-server address %q must be one IP address (the WireGuard or LAN address)", h)
	}
	if ip.IsUnspecified() || ip.IsMulticast() {
		return "", fmt.Errorf("worker: rpc-server must not listen on %q: it has no authentication, so it listens on one address only", h)
	}
	return ip.String(), nil
}

// Backends are the "host:port" entries the heartbeat reports. The
// Coordinator keeps only those on the address it recorded at enrolment.
func Backends(host string, procs []Proc) []string {
	out := make([]string, 0, len(procs))
	for _, p := range procs {
		out = append(out, net.JoinHostPort(host, strconv.Itoa(p.Port)))
	}
	return out
}

// ReportedVRAM is the GPU memory each GPU offers the Coordinator: its total
// less the host safety reserve (more when the GPU drives a display, or when
// that is unknown), never below zero.
func ReportedVRAM(gpus []gpu.Info) []int64 {
	out := make([]int64, 0, len(gpus))
	for _, g := range gpus {
		v := g.VRAMTotalMiB - int64(hostsafety.ReserveMiB(g.Display != gpu.DisplayOff))
		if v < 0 {
			v = 0
		}
		out = append(out, v)
	}
	return out
}
