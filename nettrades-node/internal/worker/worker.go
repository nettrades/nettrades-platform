// =============================================================================
// FILE: nettrades-node/internal/worker/worker.go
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
//	- One process per GPU that rpc-server can use (devices.go), chosen with
//	  -d; ports BasePort, BasePort+1, ... No GPU means one CPU process. To
//	  keep a GPU for yourself, hide it from the daemon with
//	  CUDA_VISIBLE_DEVICES, HIP_VISIBLE_DEVICES or GGML_VK_VISIBLE_DEVICES.
//	- No memory flag: rpc-server's --mem takes megabytes in some llama.cpp
//	  builds and a fraction in others, and an unknown option makes it exit
//	  and restart forever. The GPU memory reserve works through the
//	  heartbeat instead: ReportedVRAM keeps each GPU's reserve back
//	  (internal/hostsafety), and the Coordinator splits layers by what is
//	  reported.
//	- On Linux, when the daemon runs as root, rpc-server runs under its own
//	  account (AccountFor, as install-node.sh sets up since #163). If that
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
	"slices"
	"strconv"
	"strings"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/hostsafety"
)

// DefaultBasePort is the first rpc-server port, as in install-node.sh.
const DefaultBasePort = 50052

// DefaultAccount is the account rpc-server runs under on Linux.
const DefaultAccount = "nettrades-rpc"

// Config is what Plan needs.
type Config struct {
	Bin      string     // rpc-server binary
	Host     string     // the one address to listen on
	BasePort int        // first port
	Devices  []Device   // the GPUs rpc-server can use
	GPUs     []gpu.Info // what the makers' tools say about the GPUs
}

// Proc is one planned rpc-server process.
type Proc struct {
	Args   []string // after the binary
	Port   int
	Device string    // for logs and status: "CUDA0 <name>", or "cpu"
	GPU    *gpu.Info // nil on the processor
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
	n := max(len(c.Devices), 1)
	if c.BasePort < 1024 || c.BasePort+n-1 > 65534 {
		return nil, fmt.Errorf("worker: base port %d can't hold %d rpc-server ports (1024 to 65534)", c.BasePort, n)
	}
	listen := func(i int) []string { return []string{"-H", host, "-p", strconv.Itoa(c.BasePort + i)} }
	if len(c.Devices) == 0 {
		return []Proc{{Args: listen(0), Port: c.BasePort, Device: "cpu"}}, nil
	}
	procs := make([]Proc, 0, n)
	for i, g := range cards(c.Devices, c.GPUs) {
		d := c.Devices[i]
		procs = append(procs, Proc{Args: append(listen(i), "-d", d.ID), Port: c.BasePort + i, Device: d.ID + " " + d.Name, GPU: &g})
	}
	return procs, nil
}

// What one rpc-server takes of the computer's own memory before it has any
// work: the libraries and the card's driver. A compiled one (CUDA, ROCm, SYCL)
// takes about 1 GB: six of them on a computer with less than 8 GB free were
// ended by Linux again and again. The ready-made one (Vulkan) has far smaller
// libraries; half of that is a careful guess.
const (
	compiledBytes  = 1 << 30
	readyMadeBytes = 1 << 29
)

// FitMemory chooses the cards that get an rpc-server, for a computer with ram
// bytes of memory: all of them, unless they would take more than the engine
// may have (hostsafety.MemoryCapBytes, which the service's MemoryMax follows).
// Then the cards with the least memory are left, the last of them first. One
// card is always used. ram 0 means unknown, and leaves none.
func FitMemory(devs []Device, ram uint64) (use, left []Device) {
	room := hostsafety.MemoryCapBytes(ram)
	needs := func(devs []Device) (sum uint64) {
		for _, d := range devs {
			if strings.HasPrefix(d.ID, "Vulkan") {
				sum += readyMadeBytes
			} else {
				sum += compiledBytes
			}
		}
		return sum
	}
	use = slices.Clone(devs)
	for room > 0 && len(use) > 1 && needs(use) > room {
		least := 0
		for i, d := range use {
			if d.TotalMiB <= use[least].TotalMiB {
				least = i
			}
		}
		left = append(left, use[least])
		use = slices.Delete(use, least, least+1)
	}
	return use, left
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

// ReportedVRAM is the GPU memory each rpc-server offers the Coordinator, in
// the order of its ports: the card's total less the host safety reserve, never
// below zero. The reserve is larger for a card that drives a display.
//
// NVIDIA's driver says that of each card. The drivers of AMD and Intel don't,
// so for their cards it depends on the whole computer: display is whether a
// monitor is connected anywhere, or whether that is unknown
// (hostsafety.DisplayDriven). A rig without a monitor offers all its cards
// with the small reserve.
func ReportedVRAM(procs []Proc, display bool) []int64 {
	out := make([]int64, 0, len(procs))
	for _, p := range procs {
		if p.GPU == nil {
			continue
		}
		drives := display
		if p.GPU.Display != "" {
			drives = p.GPU.Display == gpu.DisplayOn
		}
		out = append(out, max(p.GPU.VRAMTotalMiB-int64(hostsafety.ReserveMiB(drives)), 0))
	}
	return out
}
