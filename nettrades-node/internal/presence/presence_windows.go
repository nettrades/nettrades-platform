// =============================================================================
// FILE: nettrades-node/internal/presence/presence_windows.go
// PURPOSE:
//
//	Windows: the session at the computer's own screen (the console), from
//	wtsapi32.dll. It can be asked by the service too, which has no screen of its
//	own. Nobody is there while nobody is signed in, or while it is locked.
//
//	WTSINFOEXW isn't in golang.org/x/sys/windows, so its two fields that are
//	needed are read at their places:
//
//	  offset  0  Level         1, or the rest means something else
//	  offset 16  SessionFlags  0 locked, 1 not locked, anything else: unknown
//	  offset 86  UserName      empty: nobody is signed in. Only whether it is
//	                           empty is looked at
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package presence

import (
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	noSession     = 0xFFFFFFFF // no session is at the screen now
	sessionInfoEx = 25         // WTSSessionInfoEx
	infoExNeeds   = 88         // bytes, to the end of the first letter of UserName
)

var (
	wtsapi32 = windows.NewLazySystemDLL("wtsapi32.dll")
	wtsQuery = wtsapi32.NewProc("WTSQuerySessionInformationW")
	wtsFree  = wtsapi32.NewProc("WTSFreeMemory")
)

func atThisComputer(context.Context) (bool, error) {
	id := windows.WTSGetActiveConsoleSessionId()
	if id == noSession {
		return false, nil
	}
	if err := wtsQuery.Find(); err != nil {
		return true, err
	}
	var buf *byte
	var n uint32
	ok, _, err := wtsQuery.Call(0, uintptr(id), sessionInfoEx, uintptr(unsafe.Pointer(&buf)), uintptr(unsafe.Pointer(&n)))
	if ok == 0 || buf == nil {
		return true, fmt.Errorf("WTSQuerySessionInformation: %w", err)
	}
	defer func() { _, _, _ = wtsFree.Call(uintptr(unsafe.Pointer(buf))) }()
	return atTheScreen(unsafe.Slice(buf, n))
}

// atTheScreen reads a WTSINFOEXW.
func atTheScreen(info []byte) (bool, error) {
	if len(info) < infoExNeeds || binary.LittleEndian.Uint32(info) != 1 {
		return true, errors.New("the state of the session can't be read")
	}
	if binary.LittleEndian.Uint16(info[86:]) == 0 {
		return false, nil
	}
	return binary.LittleEndian.Uint32(info[16:]) != 0, nil
}
