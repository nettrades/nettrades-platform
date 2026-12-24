// =============================================================================
// FILE: nettrades-netsvc/internal/hostsafety/limit_windows.go
// PURPOSE:
//   Windows parts of the host safety limits (issue #171): physical core count
//   and total RAM from kernel32, and a memory cap on the engine process with
//   a Job Object (JOB_OBJECT_LIMIT_PROCESS_MEMORY). Windows has no OOM score;
//   the cap stops the engine's allocations failing the whole machine instead.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package hostsafety

import (
	"fmt"
	"unsafe"

	"golang.org/x/sys/windows"
)

var (
	kernel32                           = windows.NewLazySystemDLL("kernel32.dll")
	procGetLogicalProcessorInfo        = kernel32.NewProc("GetLogicalProcessorInformation")
	procGlobalMemoryStatusEx           = kernel32.NewProc("GlobalMemoryStatusEx")
	relationProcessorCore       uint32 = 0 // LOGICAL_PROCESSOR_RELATIONSHIP.RelationProcessorCore
)

// systemLogicalProcessorInformation mirrors SYSTEM_LOGICAL_PROCESSOR_INFORMATION:
// a ULONG_PTR mask, a 4-byte relationship enum, and a 16-byte union. Go's
// alignment gives the same size as the C struct (32 bytes on 64-bit).
type systemLogicalProcessorInformation struct {
	ProcessorMask uintptr
	Relationship  uint32
	_             [16]byte
}

// PhysicalCores counts RelationProcessorCore entries. 0 when the call fails.
func PhysicalCores() int {
	var size uint32
	// First call reports the buffer size needed (ERROR_INSUFFICIENT_BUFFER).
	procGetLogicalProcessorInfo.Call(0, uintptr(unsafe.Pointer(&size)))
	entry := uint32(unsafe.Sizeof(systemLogicalProcessorInformation{}))
	if size == 0 || size%entry != 0 {
		return 0
	}
	buf := make([]systemLogicalProcessorInformation, size/entry)
	r, _, _ := procGetLogicalProcessorInfo.Call(uintptr(unsafe.Pointer(&buf[0])), uintptr(unsafe.Pointer(&size)))
	if r == 0 {
		return 0
	}
	n := 0
	for _, e := range buf[:size/entry] {
		if e.Relationship == relationProcessorCore {
			n++
		}
	}
	return n
}

// memoryStatusEx mirrors MEMORYSTATUSEX.
type memoryStatusEx struct {
	Length               uint32
	MemoryLoad           uint32
	TotalPhys            uint64
	AvailPhys            uint64
	TotalPageFile        uint64
	AvailPageFile        uint64
	TotalVirtual         uint64
	AvailVirtual         uint64
	AvailExtendedVirtual uint64
}

// TotalRAM is the installed physical memory in bytes, 0 when unknown.
func TotalRAM() uint64 {
	m := memoryStatusEx{Length: uint32(unsafe.Sizeof(memoryStatusEx{}))}
	r, _, _ := procGlobalMemoryStatusEx.Call(uintptr(unsafe.Pointer(&m)))
	if r == 0 {
		return 0
	}
	return m.TotalPhys
}

// AvailableRAM is the physical memory available now in bytes
// (MEMORYSTATUSEX.ullAvailPhys: free plus standby pages), 0 when unknown.
// The page file is not included.
func AvailableRAM() uint64 {
	m := memoryStatusEx{Length: uint32(unsafe.Sizeof(memoryStatusEx{}))}
	r, _, _ := procGlobalMemoryStatusEx.Call(uintptr(unsafe.Pointer(&m)))
	if r == 0 {
		return 0
	}
	return m.AvailPhys
}

// ApplyToEngine puts the engine process in a Job Object whose per-process
// memory limit is MemoryCapBytes(totalRAM). The job's handle is closed
// afterwards: the job, and its limit, last as long as the process does.
func ApplyToEngine(pid int, totalRAM uint64) error {
	limit := MemoryCapBytes(totalRAM)
	if limit == 0 {
		return nil
	}
	job, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return fmt.Errorf("create job object: %w", err)
	}
	defer windows.CloseHandle(job)
	info := windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION{}
	info.BasicLimitInformation.LimitFlags = windows.JOB_OBJECT_LIMIT_PROCESS_MEMORY
	info.ProcessMemoryLimit = uintptr(limit)
	if _, err := windows.SetInformationJobObject(job, windows.JobObjectExtendedLimitInformation,
		uintptr(unsafe.Pointer(&info)), uint32(unsafe.Sizeof(info))); err != nil {
		return fmt.Errorf("set job memory limit: %w", err)
	}
	proc, err := windows.OpenProcess(windows.PROCESS_SET_QUOTA|windows.PROCESS_TERMINATE, false, uint32(pid))
	if err != nil {
		return fmt.Errorf("open engine process: %w", err)
	}
	defer windows.CloseHandle(proc)
	if err := windows.AssignProcessToJobObject(job, proc); err != nil {
		return fmt.Errorf("assign engine to job: %w", err)
	}
	return nil
}
