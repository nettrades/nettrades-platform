// =============================================================================
// FILE: nettrades-netsvc/internal/hostsafety/limit_linux.go
// PURPOSE:
//   Linux parts of the host safety limits (issue #171): physical core count
//   from sysfs, total RAM from /proc/meminfo, and the OOM score of the engine
//   process. The system memory cap itself is the systemd unit's MemoryMax=
//   (internal/svcreg), which covers the daemon and the engine together.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package hostsafety

import (
	"bufio"
	"bytes"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// PhysicalCores counts distinct (package, core) pairs in
// /sys/devices/system/cpu/cpu*/topology. 0 when it cannot be read.
func PhysicalCores() int {
	return physicalCoresFrom("/sys/devices/system/cpu")
}

func physicalCoresFrom(root string) int {
	dirs, _ := filepath.Glob(filepath.Join(root, "cpu[0-9]*", "topology"))
	seen := map[string]bool{}
	for _, d := range dirs {
		pkg, err1 := os.ReadFile(filepath.Join(d, "physical_package_id"))
		core, err2 := os.ReadFile(filepath.Join(d, "core_id"))
		if err1 != nil || err2 != nil {
			continue
		}
		seen[strings.TrimSpace(string(pkg))+"/"+strings.TrimSpace(string(core))] = true
	}
	return len(seen)
}

// TotalRAM is MemTotal from /proc/meminfo in bytes, 0 when unknown.
func TotalRAM() uint64 {
	b, err := os.ReadFile("/proc/meminfo")
	if err != nil {
		return 0
	}
	return memTotalFrom(b)
}

// AvailableRAM is MemAvailable from /proc/meminfo in bytes: the kernel's
// estimate of what can be used now without swapping (free memory plus the
// page cache it can drop). 0 when unknown. Swap is not included.
func AvailableRAM() uint64 {
	b, err := os.ReadFile("/proc/meminfo")
	if err != nil {
		return 0
	}
	return memAvailableFrom(b)
}

func memTotalFrom(meminfo []byte) uint64 { return meminfoKB(meminfo, "MemTotal:") }

func memAvailableFrom(meminfo []byte) uint64 { return meminfoKB(meminfo, "MemAvailable:") }

// meminfoKB is the value of one /proc/meminfo line, in bytes (0: missing).
func meminfoKB(meminfo []byte, name string) uint64 {
	sc := bufio.NewScanner(bytes.NewReader(meminfo))
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) >= 2 && f[0] == name {
			kb, err := strconv.ParseUint(f[1], 10, 64)
			if err != nil {
				return 0
			}
			return kb * 1024
		}
	}
	return 0
}

// ApplyToEngine marks the engine process as the first one the kernel stops
// when memory runs out. Raising a process's own child's oom_score_adj needs
// no privilege. The memory cap is applied by systemd (MemoryMax=), so
// totalRAM is not used on Linux.
func ApplyToEngine(pid int, totalRAM uint64) error {
	_ = totalRAM
	return os.WriteFile("/proc/"+strconv.Itoa(pid)+"/oom_score_adj",
		[]byte(strconv.Itoa(EngineOOMScoreAdj)), 0)
}
