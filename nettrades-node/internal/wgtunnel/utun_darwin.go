// =============================================================================
// FILE: nettrades-node/internal/wgtunnel/utun_darwin.go
// PURPOSE:
//   The tunnel's interface on macOS: a utun, which every Mac can make, with
//   WireGuard in this program behind it (userspace.go). No kernel extension
//   and no other program has to be installed.
//
//   macOS chooses the name (utun0, utun1, …). The interface belongs to this
//   program: when it ends, however it ends, macOS removes the interface with
//   its addresses and routes. So nothing of an earlier run is ever left.
//
//   Addresses and routes are set with ifconfig and route, which are part of
//   macOS, by their whole paths.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package wgtunnel

import (
	"errors"
	"fmt"
	"log"
	"net/netip"
	"os"
	"os/exec"
	"strings"
	"time"

	"golang.zx2c4.com/wireguard/tun"
)

// open makes the interface. When a step fails, nothing of it stays.
func open(w wanted) (_ carrier, err error) {
	on, err := tun.CreateTUN("utun", w.mtu)
	if errors.Is(err, os.ErrPermission) {
		return nil, errors.New("making a network interface needs administrator rights")
	}
	if err != nil {
		return nil, fmt.Errorf("the interface can't be made: %w", err)
	}
	u, err := startUserspace(on, w.wireguard, log.Printf)
	if err != nil {
		return nil, err
	}
	defer func() {
		if err != nil {
			_ = u.close()
		}
	}()
	for _, a := range w.addresses {
		// The address twice: a utun has two ends, and the other one has none.
		words := []string{u.name(), "inet", a.String() + "/32", a.String(), "alias"}
		if a.Is6() {
			words = []string{u.name(), "inet6", a.String() + "/128", "alias"}
		}
		if _, err = macTool("/sbin/ifconfig", words...); err != nil {
			return nil, fmt.Errorf("the address %s can't be set: %w", a, err)
		}
	}
	if _, err = macTool("/sbin/ifconfig", u.name(), "up"); err != nil {
		return nil, fmt.Errorf("the interface %s can't be started: %w", u.name(), err)
	}
	for _, p := range w.networks {
		if err = macRoute(u.name(), p); err != nil {
			return nil, err
		}
	}
	return u, nil
}

// macRoute sends a network through the interface. It never replaces a route
// that is there: the network could be the one the computer is in.
func macRoute(name string, p netip.Prefix) error {
	family := "-inet"
	if p.Addr().Is6() {
		family = "-inet6"
	}
	out, err := macTool("/sbin/route", "-q", "-n", "add", family, p.String(), "-interface", name)
	// It can end well and still say that there is one.
	if strings.Contains(out, "File exists") || (err != nil && strings.Contains(err.Error(), "File exists")) {
		return fmt.Errorf("this computer already has a way to the network %s, so the tunnel can't have it too. If it is the network this computer is in, the Coordinator's private network needs other addresses", p)
	}
	return err
}

// macTool runs a program of macOS and gives what it says.
func macTool(program string, words ...string) (string, error) {
	cmd := exec.Command(program, words...)
	cmd.Env = []string{} // in English, whatever the computer's language is
	cmd.WaitDelay = 10 * time.Second
	out, err := cmd.CombinedOutput()
	said := strings.TrimSpace(string(out))
	if err != nil {
		return said, fmt.Errorf("%s: %w: %s", program, err, said)
	}
	return said, nil
}
