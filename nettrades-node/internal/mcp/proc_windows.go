// =============================================================================
// FILE: nettrades-node/internal/mcp/proc_windows.go
// PURPOSE:
//
//	An MCP server and everything that it starts are in one job object. Windows
//	ends them all when the job is closed, also when the NODE itself ends
//	without a chance to say so.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package mcp

import (
	"os/exec"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
)

func configure(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: windows.CREATE_NO_WINDOW, HideWindow: true}
}

type child struct {
	job windows.Handle
	cmd *exec.Cmd
}

func began(cmd *exec.Cmd) child {
	c := child{cmd: cmd}
	job, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return c
	}
	limits := windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION{}
	limits.BasicLimitInformation.LimitFlags = windows.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
	process, err := windows.OpenProcess(windows.PROCESS_SET_QUOTA|windows.PROCESS_TERMINATE, false, uint32(cmd.Process.Pid))
	if err == nil {
		defer func() { _ = windows.CloseHandle(process) }()
		if _, err = windows.SetInformationJobObject(job, windows.JobObjectExtendedLimitInformation, uintptr(unsafe.Pointer(&limits)), uint32(unsafe.Sizeof(limits))); err == nil {
			err = windows.AssignProcessToJobObject(job, process)
		}
	}
	if err != nil {
		_ = windows.CloseHandle(job)
		return c
	}
	c.job = job
	return c
}

// Windows has no way to ask a program without a window to stop.
func (c child) ask() { c.kill() }

func (c child) kill() {
	if c.job != 0 {
		_ = windows.TerminateJobObject(c.job, 1)
	}
	_ = c.cmd.Process.Kill()
}

func (c child) release() {
	if c.job != 0 {
		_ = windows.CloseHandle(c.job)
	}
}
