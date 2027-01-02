// =============================================================================
// FILE: nettrades-node/internal/presence/presence_windows.go
// PURPOSE:
//
//	Windows: the session at the computer's own screen (the console), from
//	wtsapi32.dll. It can be asked by the service too, which has no screen of its
//	own. Nobody is there while nobody is signed in, or while it is locked.
//
//	How long nobody touched keyboard or mouse only a program at that screen can
//	see, so the Launcher reports it. AtTheScreen says whether a program runs
//	there: with Remote Desktop or several people signed in there are more
//	sessions, and each sees only its own keyboard.
//
//	Whether a program keeps the screen on is in the system's execution state,
//	which everybody may read.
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
	"math"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	noSession     = 0xFFFFFFFF // no session is at the screen now
	sessionInfoEx = 25         // WTSSessionInfoEx
	infoExNeeds   = 88         // bytes, to the end of the first letter of UserName
	executionInfo = 16         // SystemExecutionState
	screenNeeded  = 0x2        // ES_DISPLAY_REQUIRED
)

var (
	wtsapi32 = windows.NewLazySystemDLL("wtsapi32.dll")
	wtsQuery = wtsapi32.NewProc("WTSQuerySessionInformationW")
	wtsFree  = wtsapi32.NewProc("WTSFreeMemory")
	powrprof = windows.NewLazySystemDLL("powrprof.dll")
	powerAsk = powrprof.NewProc("CallNtPowerInformation")
)

func atThisComputer(context.Context) (State, error) {
	somebody := State{Somebody: true}
	id := windows.WTSGetActiveConsoleSessionId()
	if id == noSession {
		return State{}, nil
	}
	if err := wtsQuery.Find(); err != nil {
		return somebody, err
	}
	var buf *byte
	var n uint32
	ok, _, err := wtsQuery.Call(0, uintptr(id), sessionInfoEx, uintptr(unsafe.Pointer(&buf)), uintptr(unsafe.Pointer(&n)))
	if ok == 0 || buf == nil {
		return somebody, fmt.Errorf("WTSQuerySessionInformation: %w", err)
	}
	defer func() { _, _, _ = wtsFree.Call(uintptr(unsafe.Pointer(buf))) }()
	there, err := atTheScreen(unsafe.Slice(buf, n))
	return State{Somebody: there, KeptOn: there && keptOn()}, err
}

// keptOn: a program keeps the screen on, or Windows doesn't say.
func keptOn() bool {
	if powerAsk.Find() != nil {
		return true
	}
	var state uint32
	failed, _, _ := powerAsk.Call(executionInfo, 0, 0, uintptr(unsafe.Pointer(&state)), unsafe.Sizeof(state))
	return failed != 0 || state&screenNeeded != 0
}

// AtTheScreen reports whether the program with this number runs in the session
// at the computer's own screen.
func AtTheScreen(pid int) bool {
	var session uint32
	if pid <= 0 || pid > math.MaxUint32 || windows.ProcessIdToSessionId(uint32(pid), &session) != nil {
		return false
	}
	return session == windows.WTSGetActiveConsoleSessionId()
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
