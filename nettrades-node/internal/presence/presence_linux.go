// =============================================================================
// FILE: nettrades-node/internal/presence/presence_linux.go
// PURPOSE:
//
//	Linux: the sessions of logind, as `loginctl` says them. A session counts
//	when it is a person's, at a seat of this computer (a screen with a
//	keyboard), in front, and not locked. The screen where people sign in is a
//	"greeter" and counts as nobody.
//
//	WSL: the screen belongs to Windows, which Linux can't ask. So somebody is
//	there.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package presence

import (
	"context"
	"os"
	"os/exec"
	"strings"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/hostsafety"
)

func atThisComputer(ctx context.Context) (bool, error) {
	release, err := os.ReadFile("/proc/sys/kernel/osrelease")
	if err != nil || hostsafety.IsWSL(string(release)) {
		return true, err
	}
	return sessions(ctx, func(ctx context.Context, args ...string) (string, error) {
		out, err := exec.CommandContext(ctx, "loginctl", args...).Output()
		return string(out), err
	})
}

// sessions asks logind through run.
func sessions(ctx context.Context, run func(context.Context, ...string) (string, error)) (bool, error) {
	list, err := run(ctx, "list-sessions", "--no-legend")
	if err != nil {
		return true, err
	}
	ask := []string{"show-session", "-p", "Class", "-p", "Seat", "-p", "Active", "-p", "LockedHint"}
	n := len(ask)
	for line := range strings.Lines(list) {
		if f := strings.Fields(line); len(f) > 0 {
			ask = append(ask, f[0])
		}
	}
	if len(ask) == n {
		return false, nil // a server where nobody is signed in
	}
	said, err := run(ctx, ask...)
	if err != nil {
		return true, err // one may have ended in this moment: asked again soon
	}
	// One block of lines for each session, with an empty line between them.
	for block := range strings.SplitSeq(said, "\n\n") {
		if strings.TrimSpace(block) == "" {
			continue
		}
		is := map[string]string{}
		for line := range strings.Lines(block) {
			if name, value, ok := strings.Cut(strings.TrimSpace(line), "="); ok {
				is[name] = value
			}
		}
		person := is["Class"] != "greeter" && !strings.HasPrefix(is["Class"], "manager") && !strings.HasPrefix(is["Class"], "background")
		if person && is["Seat"] != "" && is["Active"] != "no" && is["LockedHint"] != "yes" {
			return true, nil
		}
	}
	return false, nil
}
