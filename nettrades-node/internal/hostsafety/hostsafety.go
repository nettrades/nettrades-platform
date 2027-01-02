// =============================================================================
// FILE: nettrades-node/internal/hostsafety/hostsafety.go
// PURPOSE:
//   Safety limits that keep the computer a NODE runs on usable (issue #171,
//   docs/developer/node-host-safety.md section 7). They are always on:
//
//   - GPU memory reserve. llama-server's --fit (on by default in the pinned
//     b13047) places as many layers as fit while leaving --fit-target MiB
//     free on every GPU. --fit only adjusts arguments that were not given, so
//     the daemon must NOT pass -ngl: an explicit "-ngl 99" stops the fit and
//     fills the GPU, which is what froze desktops before. The reserve is
//     larger when a GPU drives a display, because the desktop needs memory.
//   - Short GPU jobs (--ubatch-size 128) when a display is driven, so the
//     desktop gets the GPU between batches (and Windows does not reset the
//     display driver after its 2 s timeout).
//   - Low CPU priority (--prio -1), no busy-waiting (--poll 0), and two
//     physical cores left for the person using the computer.
//   - A cap on system memory, and the engine marked as the first process the
//     kernel stops when memory runs out (limit_*.go).
//
//   Everything here is computed from facts passed in (GPU list, connector
//   states, core count), so the rules are unit-tested without hardware.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package hostsafety

import (
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

const (
	// ReserveDisplayMiB is left free on every GPU when a GPU drives a display
	// (or when that cannot be determined). ReserveHeadlessMiB is left free
	// when no display is driven. Both stay well below 4096: llama.cpp issue
	// 20308 reports --fit-target values above that overflowing on Windows.
	ReserveDisplayMiB  = 1536
	ReserveHeadlessMiB = 512

	// DisplayUBatch is the physical batch size when a display is driven.
	// llama.cpp's default (512) is kept otherwise.
	DisplayUBatch = 128

	// CoresKept is how many physical cores are left for the person using
	// the computer.
	CoresKept = 2

	// RAMKeptBytes is the system memory left for the operating system and the
	// desktop when the engine's memory is capped.
	RAMKeptBytes = 4 << 30

	// EngineOOMScoreAdj makes the Linux kernel stop the engine before the
	// desktop session when memory runs out (range -1000..1000; 0 is normal).
	EngineOOMScoreAdj = 500
)

// Host is what the limits are computed from.
type Host struct {
	GPUs gpu.Result
	// Display is true when a GPU drives a display, or when that cannot be
	// determined. See DisplayDriven.
	Display bool
	// PhysicalCores is the number of physical CPU cores (0 = unknown).
	PhysicalCores int
}

// Threads is the --threads value: physical cores minus CoresKept, at least
// 1. With the core count unknown, half the logical CPUs (most desktop CPUs
// have two threads per core) is used instead.
func Threads(physicalCores, logicalCPUs int) int {
	n := physicalCores
	if n <= 0 {
		n = logicalCPUs / 2
	}
	n -= CoresKept
	if n < 1 {
		n = 1
	}
	return n
}

// ReserveMiB is the --fit-target value for a host.
func ReserveMiB(display bool) int {
	if display {
		return ReserveDisplayMiB
	}
	return ReserveHeadlessMiB
}

// LlamaArgs returns the default llama-server arguments for a host.
//
// With a GPU llama.cpp can use, layers are placed by --fit with the reserve
// as the margin; on the CPU only, -ngl 0 keeps every layer on the CPU (an
// integrated GPU with a Vulkan build can be slower than the CPU). The CPU
// limits apply in both cases.
func LlamaArgs(h Host) []string {
	var args []string
	if h.GPUs.HasOffloadGPU() {
		args = append(args, "--fit", "on", "--fit-target", strconv.Itoa(ReserveMiB(h.Display)))
		if h.Display {
			args = append(args, "--ubatch-size", strconv.Itoa(DisplayUBatch))
		}
	} else {
		args = append(args, "-ngl", "0")
	}
	return append(args,
		"--prio", "-1",
		"--poll", "0",
		"--threads", strconv.Itoa(Threads(h.PhysicalCores, runtime.NumCPU())),
	)
}

// DisplayDriven decides whether a GPU drives a display. It answers false
// only on positive evidence that no display is driven, because a wrong
// "false" makes the reserve too small for the desktop:
//
//   - not Linux (Windows, macOS): true. These always have a desktop.
//   - WSL: true. The GPU drives the Windows desktop, which Linux cannot see.
//   - an NVIDIA GPU reports display_active Enabled: true.
//   - DRM connector states were read: true if any is "connected".
//   - no connector states, and every GPU is NVIDIA reporting
//     display_active Disabled (a server without nvidia-drm): false.
//   - otherwise unknown: true.
func DisplayDriven(goos string, wsl bool, gpus []gpu.Info, connectorStates []string) bool {
	if goos != "linux" || wsl {
		return true
	}
	for _, g := range gpus {
		if g.Display == gpu.DisplayOn {
			return true
		}
	}
	if len(connectorStates) > 0 {
		for _, s := range connectorStates {
			if strings.TrimSpace(s) == "connected" {
				return true
			}
		}
		return false
	}
	if len(gpus) == 0 {
		return true
	}
	for _, g := range gpus {
		if g.Vendor != "nvidia" || g.Display != gpu.DisplayOff {
			return true
		}
	}
	return false
}

// ConnectorStates reads every DRM connector's status file under root
// (normally /sys/class/drm): one "connected", "disconnected" or "unknown"
// per connector. Unreadable or missing files give an empty list, which
// DisplayDriven treats as unknown.
func ConnectorStates(root string) []string {
	files, _ := filepath.Glob(filepath.Join(root, "card*-*", "status"))
	var out []string
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			continue
		}
		out = append(out, strings.TrimSpace(string(b)))
	}
	return out
}

// IsWSL reports whether this Linux runs under Windows Subsystem for Linux,
// from the kernel release string (/proc/sys/kernel/osrelease), which
// contains "microsoft" on both WSL 1 and WSL 2.
func IsWSL(osrelease string) bool {
	return strings.Contains(strings.ToLower(osrelease), "microsoft")
}

// MemoryCapBytes is the most system memory the engine may use: total RAM
// minus RAMKeptBytes, but never less than half the RAM, so a small machine
// can still load a small model. 0 (no cap) when the total is unknown.
func MemoryCapBytes(totalRAM uint64) uint64 {
	if totalRAM == 0 {
		return 0
	}
	half := totalRAM / 2
	if totalRAM <= RAMKeptBytes || totalRAM-RAMKeptBytes < half {
		return half
	}
	return totalRAM - RAMKeptBytes
}

// ParseVMStat reads macOS vm_stat output: the pages macOS can hand to a
// program without swapping (free, inactive, speculative and purgeable)
// times the page size in its first line. 0 when the page size or the free
// count is missing. Compressed and wired pages are not counted.
func ParseVMStat(out []byte) uint64 {
	var page, pages uint64
	var sawFree bool
	for _, line := range strings.Split(string(out), "\n") {
		if i := strings.Index(line, "page size of "); i >= 0 {
			f := strings.Fields(line[i+len("page size of "):])
			if len(f) > 0 {
				page, _ = strconv.ParseUint(f[0], 10, 64)
			}
			continue
		}
		name, val, ok := strings.Cut(line, ":")
		if !ok {
			continue
		}
		switch strings.TrimSpace(name) {
		case "Pages free", "Pages inactive", "Pages speculative", "Pages purgeable":
			n, err := strconv.ParseUint(strings.TrimSuffix(strings.TrimSpace(val), "."), 10, 64)
			if err != nil {
				return 0
			}
			pages += n
			sawFree = sawFree || strings.TrimSpace(name) == "Pages free"
		}
	}
	if page == 0 || !sawFree {
		return 0
	}
	return pages * page
}

// Monitor remembers whether this computer has had a monitor since the NODE
// started. Some monitors count as disconnected when they are switched off, and
// the desktop keeps its GPU memory then. So the answer changes once at most,
// from no to yes.
type Monitor struct {
	// Driven is whether a display is driven now, or whether that is unknown.
	Driven func() bool

	mu   sync.Mutex
	seen bool
}

// NewMonitor looks at this computer. gpus are its cards.
func NewMonitor(gpus func() []gpu.Info) *Monitor {
	osrelease, _ := os.ReadFile("/proc/sys/kernel/osrelease")
	wsl := IsWSL(string(osrelease))
	return &Monitor{Driven: func() bool {
		return DisplayDriven(runtime.GOOS, wsl, gpus(), ConnectorStates("/sys/class/drm"))
	}}
}

// Seen reports whether there is a monitor, or was one.
func (m *Monitor) Seen() bool {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.seen = m.seen || m.Driven()
	return m.seen
}

// Detect gathers the facts for LlamaArgs on this machine.
func Detect(g gpu.Result) Host {
	osrelease, _ := os.ReadFile("/proc/sys/kernel/osrelease")
	return Host{
		GPUs:          g,
		Display:       DisplayDriven(runtime.GOOS, IsWSL(string(osrelease)), g.GPUs, ConnectorStates("/sys/class/drm")),
		PhysicalCores: PhysicalCores(),
	}
}
