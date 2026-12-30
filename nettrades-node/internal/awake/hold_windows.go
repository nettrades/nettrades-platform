// =============================================================================
// FILE: nettrades-node/internal/awake/hold_windows.go
// PURPOSE:
//
//	Windows: a power request for the system, which `powercfg /requests` shows
//	with its reason. Not one for the display.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package awake

import (
	"fmt"
	"unsafe"

	"golang.org/x/sys/windows"
)

var (
	kernel32                 = windows.NewLazySystemDLL("kernel32.dll")
	procPowerCreateRequest   = kernel32.NewProc("PowerCreateRequest")
	procPowerSetRequest      = kernel32.NewProc("PowerSetRequest")
	procPowerClearRequest    = kernel32.NewProc("PowerClearRequest")
	procGetSystemPowerStatus = kernel32.NewProc("GetSystemPowerStatus")
)

const (
	powerRequestSystemRequired = 1 // POWER_REQUEST_TYPE
	reasonSimpleString         = 1 // POWER_REQUEST_CONTEXT_SIMPLE_STRING
)

// reasonContext mirrors REASON_CONTEXT with a simple string. The union is as
// large as its other member: a handle, two numbers and a pointer.
type reasonContext struct {
	version uint32 // POWER_REQUEST_CONTEXT_VERSION, 0
	flags   uint32
	reason  *uint16
	_       [2]uintptr
}

func systemHold() (func(), error) {
	why, err := windows.UTF16PtrFromString("NETTRADES: an answer or a download is on its way")
	if err != nil {
		return nil, err
	}
	context := reasonContext{flags: reasonSimpleString, reason: why}
	h, _, err := procPowerCreateRequest.Call(uintptr(unsafe.Pointer(&context)))
	if windows.Handle(h) == windows.InvalidHandle || h == 0 {
		return nil, fmt.Errorf("PowerCreateRequest: %w", err)
	}
	if ok, _, err := procPowerSetRequest.Call(h, powerRequestSystemRequired); ok == 0 {
		windows.CloseHandle(windows.Handle(h))
		return nil, fmt.Errorf("PowerSetRequest: %w", err)
	}
	return func() {
		procPowerClearRequest.Call(h, powerRequestSystemRequired)
		windows.CloseHandle(windows.Handle(h))
	}, nil
}

// systemPowerStatus mirrors SYSTEM_POWER_STATUS.
type systemPowerStatus struct {
	acLineStatus        byte // 0: battery, 1: mains, 255: unknown
	batteryFlag         byte
	batteryLifePercent  byte
	systemStatusFlag    byte
	batteryLifeTime     uint32
	batteryFullLifeTime uint32
}

func systemOnBattery() bool {
	var s systemPowerStatus
	ok, _, _ := procGetSystemPowerStatus.Call(uintptr(unsafe.Pointer(&s)))
	return ok != 0 && s.acLineStatus == 0
}
