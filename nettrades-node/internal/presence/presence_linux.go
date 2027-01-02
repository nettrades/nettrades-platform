// =============================================================================
// FILE: nettrades-node/internal/presence/presence_linux.go
// PURPOSE:
//
//	Linux: the sessions of logind, as `loginctl` says them. A session counts
//	when it is a person's, at a seat of this computer (a screen with a
//	keyboard), in front, and not locked. The screen where people sign in is a
//	"greeter" and counts as nobody.
//
//	The time without keyboard and mouse: a desktop tells logind when its session
//	became idle, and logind sees it itself for a text screen. A desktop that
//	never does looks used. A program that keeps the screen on either stops that,
//	or holds logind's "idle" block.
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
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/hostsafety"
)

func atThisComputer(ctx context.Context) (State, error) {
	release, err := os.ReadFile("/proc/sys/kernel/osrelease")
	if err != nil || hostsafety.IsWSL(string(release)) {
		return State{Somebody: true}, err
	}
	return sessions(ctx, time.Now(), func(ctx context.Context, args ...string) (string, error) {
		out, err := exec.CommandContext(ctx, "loginctl", args...).Output()
		return string(out), err
	})
}

// sessions asks logind through run.
func sessions(ctx context.Context, now time.Time, run func(context.Context, ...string) (string, error)) (State, error) {
	somebody := State{Somebody: true}
	list, err := run(ctx, "list-sessions", "--no-legend")
	if err != nil {
		return somebody, err
	}
	ask := []string{"show-session", "-p", "Class", "-p", "Seat", "-p", "Active", "-p", "LockedHint", "-p", "IdleHint", "-p", "IdleSinceHint"}
	n := len(ask)
	for line := range strings.Lines(list) {
		if f := strings.Fields(line); len(f) > 0 {
			ask = append(ask, f[0])
		}
	}
	if len(ask) == n {
		return State{}, nil // a server where nobody is signed in
	}
	said, err := run(ctx, ask...)
	if err != nil {
		return somebody, err // one may have ended in this moment: asked again soon
	}
	found := State{}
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
			idle := idleFor(is, now)
			if idle == 0 {
				return somebody, nil
			}
			if !found.Somebody || idle < found.Idle {
				found = State{Somebody: true, Idle: idle}
			}
		}
	}
	if found.Somebody {
		held, err := run(ctx, "show-session", "-p", "BlockInhibited")
		found.KeptOn = err != nil || keepsOn(held)
	}
	return found, nil
}

// idleFor is how long a session has been idle, 0 when it isn't or doesn't say.
func idleFor(is map[string]string, now time.Time) time.Duration {
	since, err := strconv.ParseInt(is["IdleSinceHint"], 10, 64) // microseconds since 1970
	if is["IdleHint"] != "yes" || err != nil || since <= 0 {
		return 0
	}
	return max(now.Sub(time.UnixMicro(since)), 0)
}

// keepsOn reads "BlockInhibited=sleep:idle".
func keepsOn(said string) bool {
	_, what, ok := strings.Cut(strings.TrimSpace(said), "=")
	return !ok || slices.Contains(strings.Split(what, ":"), "idle")
}

// AtTheScreen: logind says how long nobody touched anything.
func AtTheScreen(int) bool { return false }
