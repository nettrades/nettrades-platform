// =============================================================================
// FILE: nettrades-node/wireguard_darwin.go
// PURPOSE:
//   The service of the tunnel on macOS (wireguard_unix.go): a LaunchDaemon,
//   which launchd starts as root with the computer.
//
//   launchd can't take single rights away, as systemd does on Linux. Root is
//   needed to make the interface, its addresses and its routes. Once they are
//   there, the service gives root up for good and goes on as "nobody", which can
//   change nothing on the computer.
//
// FILES (root only, but for the last two):
//   /Library/Application Support/NETTRADES/wireguard/private.key
//                            this computer's key. It never leaves the computer
//                            and is never shown.
//   …/wireguard/tunnel.json  the checked configuration
//   /Library/PrivilegedHelperTools/ai.nettrades.wireguard/nettrades-node
//                            the program the service runs: a copy that only root
//                            can change
//   /Library/Logs/NETTRADES/wireguard.log       what the service says
//   /var/run/nettrades-wireguard/status.json    how the connection is; no secret
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"os/user"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/svcreg"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgtunnel"
)

// Where it all is. Tests use their own places.
var (
	wireguardDir        = "/Library/Application Support/NETTRADES/wireguard"
	wireguardProgramDir = "/Library/PrivilegedHelperTools/" + svcreg.TunnelLabel
	wireguardUnitPath   = "/Library/LaunchDaemons/" + svcreg.TunnelLabel + ".plist"
	wireguardStatusFile = "/var/run/nettrades-wireguard/status.json"
	wireguardLog        = "/Library/Logs/NETTRADES/wireguard.log"

	wireguardReadyIn = 20 * time.Second

	// launchctl runs launchctl and gives what it says.
	launchctl = func(ctx context.Context, args ...string) ([]byte, error) {
		return exec.CommandContext(ctx, "/bin/launchctl", args...).CombinedOutput()
	}
)

// wireguardWhy is the command that shows why the tunnel isn't running.
const wireguardWhy = "sudo tail -n 20 /Library/Logs/NETTRADES/wireguard.log"

const tunnelService = "system/" + svcreg.TunnelLabel

func wireguardStartNew(program string) error {
	text, err := svcreg.TunnelPlist(program, []string{"wireguard", "run"}, wireguardLog)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(wireguardLog), 0o755); err != nil {
		return err
	}
	if err := wireguardTurn(false); err != nil {
		return err
	}
	if err := os.WriteFile(wireguardUnitPath, []byte(text), 0o644); err != nil {
		return err
	}
	return wireguardTurn(true)
}

// wireguardTurn starts the service and waits until the tunnel is up, or stops
// it until the next start of the computer. Either can be asked twice.
func wireguardTurn(on bool) error {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	loaded := func() bool {
		_, err := launchctl(ctx, "print", tunnelService)
		return err == nil
	}
	if !on {
		if loaded() {
			if out, err := launchctl(ctx, "bootout", tunnelService); err != nil && loaded() {
				return fmt.Errorf("launchctl bootout: %v: %s", err, out)
			}
		}
		// launchd lets it finish first. Only then can it be started again.
		for loaded() {
			select {
			case <-ctx.Done():
				return errors.New("the tunnel's service doesn't end. Try again")
			case <-time.After(200 * time.Millisecond):
			}
		}
		return nil
	}
	if !loaded() {
		_ = os.Remove(wireguardStatusFile) // of an earlier run that was killed
		if out, err := launchctl(ctx, "bootstrap", "system", wireguardUnitPath); err != nil {
			return fmt.Errorf("launchctl bootstrap: %v: %s", err, out)
		}
	}
	// launchd says that it started the program, not that the tunnel is up.
	for end := time.Now().Add(wireguardReadyIn); ; time.Sleep(200 * time.Millisecond) {
		if s, err := wgtunnel.ReadStatus(wireguardStatusFile, true, time.Now()); err == nil && s.Running {
			return nil
		}
		if time.Now().After(end) {
			return fmt.Errorf("the tunnel doesn't start. macOS goes on trying. Why: %s", wireguardWhy)
		}
	}
}

func wireguardRemoveService() error {
	if err := wireguardTurn(false); err != nil {
		return err
	}
	for _, file := range []string{wireguardUnitPath, wireguardLog} {
		if err := os.Remove(file); err != nil && !errors.Is(err, os.ErrNotExist) {
			return err
		}
	}
	return os.RemoveAll(filepath.Dir(wireguardStatusFile))
}

// wireguardPlace makes the folder for the report. macOS empties /var/run when the
// computer starts.
func wireguardPlace() error { return os.MkdirAll(filepath.Dir(wireguardStatusFile), 0o755) }

// wireguardUp is called once the tunnel is up: the service gives up root. What
// it still does needs no right: it writes its report in a folder of its own.
func wireguardUp() error {
	nobody, err := user.Lookup("nobody")
	if err != nil {
		return err
	}
	uid, err := strconv.ParseInt(nobody.Uid, 10, 64)
	if err != nil {
		return err
	}
	gid, err := strconv.ParseInt(nobody.Gid, 10, 64)
	if err != nil {
		return err
	}
	for _, path := range []string{filepath.Dir(wireguardStatusFile), wireguardStatusFile} {
		if err := os.Chown(path, int(int32(uid)), int(int32(gid))); err != nil {
			return err
		}
	}
	if err := errors.Join(syscall.Setgroups([]int{int(int32(gid))}), syscall.Setgid(int(int32(gid))), syscall.Setuid(int(int32(uid)))); err != nil {
		return fmt.Errorf("the service can't give up its rights, so it ends: %w", err)
	}
	if syscall.Setuid(0) == nil || strings.TrimSpace(strconv.Itoa(os.Geteuid())) == "0" {
		return errors.New("the service still has its rights, so it ends")
	}
	return nil
}
