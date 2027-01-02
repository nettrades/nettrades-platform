// =============================================================================
// FILE: nettrades-node/internal/sandbox/seatbelt_darwin.go
// PURPOSE:
//   The macOS half of the engine sandbox (#246): the sandbox that is part of
//   macOS. Any program can use it to give up rights, without an administrator.
//
//   sandbox-exec (ours, sandbox.go) becomes /usr/bin/sandbox-exec, the program of
//   macOS, which takes the rules (seatbelt.go) and then becomes the engine. So
//   the engine is confined from its first instruction, and keeps its process ID.
//   Apple calls that program deprecated for developers of apps, who have another
//   way, and uses the same sandbox for macOS itself. Should it ever be gone,
//   Detect says "unavailable".
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package sandbox

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

const systemSandbox = "/usr/bin/sandbox-exec"

// ABI is 0: there is no Landlock here.
func ABI() int { return 0 }

// Detect tries it: a program must run under the rules and be refused a file that
// isn't named in them. Only then is the engine called confined.
func Detect(enabled bool) Level {
	if !enabled {
		return LevelOff
	}
	rules, err := seatbelt(Policy{Exec: []string{"/bin/cat"}}, "")
	if err != nil {
		return LevelUnavailable
	}
	try := func(file string) error {
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer cancel()
		return exec.CommandContext(ctx, systemSandbox, "-p", rules, "/bin/cat", file).Run()
	}
	if try("/dev/null") != nil || try("/private/etc/hosts") == nil {
		return LevelUnavailable
	}
	return LevelFull
}

// Main is the sandbox-exec subcommand: become the program after "--", under the
// policy on the command line. It returns only on failure, and the program isn't
// run then.
func Main(args []string) error {
	p, argv, err := ParseArgs(args)
	if err != nil {
		return err
	}
	for _, paths := range []*[]string{&p.Read, &p.Write, &p.Exec} {
		*paths = resolved(*paths)
	}
	rules, err := seatbelt(p, metalCache())
	if err != nil {
		return fmt.Errorf("sandbox-exec: the engine was not started: %w", err)
	}
	err = syscall.Exec(systemSandbox, append([]string{systemSandbox, "-p", rules}, argv...), os.Environ())
	return fmt.Errorf("sandbox-exec: the engine was not started: %w", err)
}

// resolved adds to each path the one behind its links. The sandbox compares the
// real one: /var is /private/var.
func resolved(paths []string) []string {
	var out []string
	for _, p := range paths {
		out = append(out, p)
		if r, err := filepath.EvalSymlinks(p); err == nil && r != p {
			out = append(out, r)
		}
	}
	return out
}

// metalCache is the person's folder for what programs compile, beside their
// folder for temporary files: /var/folders/xx/yyyy/C and …/T.
func metalCache() string {
	tmp, err := filepath.EvalSymlinks(os.TempDir())
	if err != nil || !strings.HasPrefix(tmp, "/private/var/folders/") || filepath.Base(tmp) != "T" {
		return ""
	}
	return filepath.Join(filepath.Dir(tmp), "C")
}

// Wrap makes cmd start through `self sandbox-exec` under p.
func Wrap(cmd *exec.Cmd, self string, p Policy) { wrap(cmd, self, p) }

// EnginePolicy is what llama-server may touch: its own folder, the models folder
// and its run folder, and the graphics card.
func EnginePolicy(serverBin, modelsDir, runDir string) Policy {
	return Policy{Read: []string{filepath.Dir(serverBin), modelsDir, runDir}, Exec: []string{serverBin}, Graphics: true}
}

// AlonePolicy is for a program that gets what it works on from the NODE and
// needs nothing of this computer but the system's libraries, to start.
func AlonePolicy() Policy { return Policy{} }
