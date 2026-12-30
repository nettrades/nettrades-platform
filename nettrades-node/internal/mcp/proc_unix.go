//go:build !windows

// =============================================================================
// FILE: nettrades-node/internal/mcp/proc_unix.go
// PURPOSE:
//
//	An MCP server and everything that it starts are one group of processes, so
//	they are stopped together.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package mcp

import (
	"os/exec"
	"syscall"
)

func configure(cmd *exec.Cmd) { cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true} }

type child struct{ group int }

func began(cmd *exec.Cmd) child { return child{cmd.Process.Pid} }

func (c child) ask()     { _ = syscall.Kill(-c.group, syscall.SIGTERM) }
func (c child) kill()    { _ = syscall.Kill(-c.group, syscall.SIGKILL) }
func (c child) release() {}
