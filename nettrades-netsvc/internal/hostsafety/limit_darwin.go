// =============================================================================
// FILE: nettrades-netsvc/internal/hostsafety/limit_darwin.go
// PURPOSE:
//   macOS parts of the host safety limits (issue #171). macOS has no per-
//   process memory cap or OOM score a user process can set; the engine's
//   low priority (--prio -1) and the GPU reserve are the limits there.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package hostsafety

import "golang.org/x/sys/unix"

// PhysicalCores is sysctl hw.physicalcpu, 0 when unknown.
func PhysicalCores() int {
	n, err := unix.SysctlUint32("hw.physicalcpu")
	if err != nil {
		return 0
	}
	return int(n)
}

// TotalRAM is sysctl hw.memsize in bytes, 0 when unknown.
func TotalRAM() uint64 {
	n, err := unix.SysctlUint64("hw.memsize")
	if err != nil {
		return 0
	}
	return n
}

// ApplyToEngine does nothing on macOS (see the file header).
func ApplyToEngine(pid int, totalRAM uint64) error { return nil }
