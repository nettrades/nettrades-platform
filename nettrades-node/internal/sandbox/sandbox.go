// =============================================================================
// FILE: nettrades-node/internal/sandbox/sandbox.go
// PURPOSE:
//   Runs the inference engine (llama-server) with reduced rights (issue #190).
//
//   On Linux the engine is confined with Landlock, which needs no privileges,
//   so the ordinary per-user daemon can use it. The daemon does not start
//   llama-server directly: it starts itself again with the hidden
//   `sandbox-exec` subcommand, which
//     1. sets no_new_privs and builds a Landlock ruleset from the policy
//        given on its command line,
//     2. restricts itself, and
//     3. replaces itself (execve) with llama-server.
//   The engine is therefore restricted from its very first instruction, and
//   keeps the process ID the supervisor and the host safety limits know.
//
//   What the engine may do (everything else is refused by the kernel):
//     - read:       the models folder, the engine's own folder, its run
//                   folder (the per-run API key), shared libraries, GPU
//                   driver files, and the parts of /sys and /proc that GPU
//                   and CPU detection read;
//     - read/write: /dev/shm, the GPU device nodes and its own threads;
//     - execute:    llama-server itself and the dynamic loader;
//     - network:    bind its own port only, and no outgoing TCP connection
//                   (Landlock ABI 4, Linux 6.7, and later); no Internet
//                   socket other than plain TCP, and no io_uring (a seccomp
//                   filter, seccomp_linux.go).
//   Device ioctls are not restricted (LANDLOCK_ACCESS_FS_IOCTL_DEV is never
//   handled), so the GPU drivers keep working.
//
//   The level the kernel can give is reported on the daemon's /health as
//   engine_sandbox: full, partial (files only, kernels 5.13 to 6.6),
//   unavailable (no Landlock), or off (--engine-sandbox off).
//
//   On a kernel with Landlock, a policy that can't be applied stops the
//   engine from starting: it never falls back to running unconfined. On a
//   kernel without Landlock the engine starts as before, and /health says
//   so.
//
//   On macOS the same is done with the sandbox of macOS (#246,
//   seatbelt_darwin.go): the same files, no outgoing connection, its own port
//   only, and the graphics card.
//
//   On Windows the program gets a token with fewer rights (#245,
//   restricted_windows.go): the same files, and what every user of the computer
//   may read. The network isn't limited there, so the level is "partial".
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package sandbox

import (
	"errors"
	"fmt"
	"os/exec"
	"path/filepath"
	"strconv"
)

// Command is the hidden subcommand of nettrades-node that applies the
// policy and then runs the engine.
const Command = "sandbox-exec"

// Level is what /health reports as engine_sandbox.
type Level string

const (
	LevelFull        Level = "full"        // files and network
	LevelPartial     Level = "partial"     // files only
	LevelUnavailable Level = "unavailable" // the system has nothing for it
	LevelOff         Level = "off"         // switched off with --engine-sandbox off
)

// LevelFor maps a Landlock ABI version to the protection it gives. ABI 0
// means Landlock is missing or switched off in the kernel. Network rules
// arrived in ABI 4 (Linux 6.7).
func LevelFor(abi int, enabled bool) Level {
	switch {
	case !enabled:
		return LevelOff
	case abi >= 4:
		return LevelFull
	case abi >= 1:
		return LevelPartial
	default:
		return LevelUnavailable
	}
}

// Policy is what the engine may touch. Paths that don't exist on this
// computer are skipped, so one policy fits computers with and without a
// given GPU driver.
type Policy struct {
	Read     []string // files and folders the engine may read
	Write    []string // files and folders it may read and write
	Exec     []string // files it may execute
	BindPort int      // the one TCP port it may bind; 0 = none
	Graphics bool     // macOS: it may use the graphics card. On Linux that is a matter of paths
	Env      []string // Windows: variables that it gets beside those of the NODE
}

// args renders the policy as sandbox-exec flags.
func (p Policy) args() []string {
	var a []string
	for _, r := range p.Read {
		a = append(a, "--read", r)
	}
	for _, w := range p.Write {
		a = append(a, "--write", w)
	}
	for _, x := range p.Exec {
		a = append(a, "--exec", x)
	}
	if p.Graphics {
		a = append(a, "--graphics")
	}
	if p.BindPort > 0 {
		a = append(a, "--bind-port", strconv.Itoa(p.BindPort))
	}
	return a
}

// ParseArgs reads the sandbox-exec command line: the policy flags, then
// "--", then the program and its arguments. The program must be an
// absolute path, and it is always added to the files that may be executed.
func ParseArgs(args []string) (Policy, []string, error) {
	var p Policy
	for i := 0; i < len(args); i++ {
		flag := args[i]
		if flag == "--" {
			argv := args[i+1:]
			if len(argv) == 0 {
				return p, nil, errors.New("sandbox-exec: no program after --")
			}
			if !filepath.IsAbs(argv[0]) {
				return p, nil, fmt.Errorf("sandbox-exec: the program must be an absolute path, not %q", argv[0])
			}
			p.Exec = append(p.Exec, argv[0])
			return p, argv, nil
		}
		if flag == "--graphics" {
			p.Graphics = true
			continue
		}
		if i+1 >= len(args) {
			return p, nil, fmt.Errorf("sandbox-exec: %s needs a value", flag)
		}
		val := args[i+1]
		i++
		switch flag {
		case "--read":
			p.Read = append(p.Read, val)
		case "--write":
			p.Write = append(p.Write, val)
		case "--exec":
			p.Exec = append(p.Exec, val)
		case "--bind-port":
			n, err := strconv.Atoi(val)
			if err != nil || n < 1 || n > 65535 {
				return p, nil, fmt.Errorf("sandbox-exec: --bind-port must be 1 to 65535, not %q", val)
			}
			p.BindPort = n
		default:
			return p, nil, fmt.Errorf("sandbox-exec: unknown flag %q", flag)
		}
	}
	return p, nil, errors.New("sandbox-exec: missing -- before the program")
}

// portArg returns the value of llama-server's --port argument, or 0.
func portArg(args []string) int {
	for i := 0; i+1 < len(args); i++ {
		if args[i] == "--port" {
			if n, err := strconv.Atoi(args[i+1]); err == nil && n > 0 && n <= 65535 {
				return n
			}
		}
	}
	return 0
}

// wrap rewrites cmd so that self runs it through sandbox-exec under p. The
// bind port comes from the command's own --port argument, so a model swap
// (which picks a new port) gets the right rule without the caller knowing.
func wrap(cmd *exec.Cmd, self string, p Policy) {
	if p.BindPort == 0 {
		p.BindPort = portArg(cmd.Args)
	}
	argv := append([]string{self, Command}, p.args()...)
	argv = append(argv, "--", cmd.Path)
	if len(cmd.Args) > 1 {
		argv = append(argv, cmd.Args[1:]...)
	}
	cmd.Path, cmd.Args = self, argv
}
