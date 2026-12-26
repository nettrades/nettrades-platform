package main

// =============================================================================
// listener_linux.go — whose program listens on the NODE's port (issue #673)
// =============================================================================
// The kernel lists every listening TCP socket with the account that opened it
// (/proc/net/tcp, /proc/net/tcp6). terminal.go sends the API token only when
// that account is the person's own, or root.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

import (
	"encoding/binary"
	"encoding/hex"
	"fmt"
	"net/netip"
	"os"
	"slices"
	"strconv"
	"strings"
)

const startHint = "systemctl --user start nettrades-node"

// ownListener reports whether the listener on a is this account's (or
// root's). os.ErrNotExist: nothing listens there.
func ownListener(a netip.AddrPort) (bool, error) {
	var tables []string
	for _, f := range []string{"/proc/net/tcp", "/proc/net/tcp6"} {
		b, err := os.ReadFile(f)
		if err != nil && !os.IsNotExist(err) { // no tcp6: IPv6 is off
			return false, err
		}
		tables = append(tables, string(b))
	}
	return ownerIn(tables, a, os.Getuid())
}

// ownerIn looks a up in the kernel's tables. A listener on every address
// ("any") would answer for a as well, so it counts too; all of them must
// belong to uid or root.
func ownerIn(tables []string, a netip.AddrPort, uid int) (bool, error) {
	found := false
	for _, table := range tables {
		for _, line := range strings.Split(table, "\n") {
			f := strings.Fields(line)
			if len(f) < 8 || f[3] != "0A" { // 0A: listening
				continue
			}
			at, err := kernelAddr(f[1])
			if err != nil {
				return false, err
			}
			ip := at.Addr().Unmap()
			if at.Port() != a.Port() || (ip != a.Addr().Unmap() && !ip.IsUnspecified()) {
				continue
			}
			owner, err := strconv.Atoi(f[7])
			if err != nil {
				return false, fmt.Errorf("the kernel's list of sockets has the account %q", f[7])
			}
			if owner != uid && owner != 0 {
				return false, nil
			}
			found = true
		}
	}
	if !found {
		return false, os.ErrNotExist
	}
	return true, nil
}

// kernelAddr reads "0100007F:BAB8": the address in words of 4 bytes, each in
// the computer's own byte order, and the port.
func kernelAddr(s string) (netip.AddrPort, error) {
	host, port, _ := strings.Cut(s, ":")
	b, err := hex.DecodeString(host)
	p, perr := strconv.ParseUint(port, 16, 16)
	if err != nil || perr != nil || (len(b) != 4 && len(b) != 16) {
		return netip.AddrPort{}, fmt.Errorf("the kernel's list of sockets has the address %q", s)
	}
	if binary.NativeEndian.Uint16([]byte{1, 0}) == 1 { // little-endian
		for i := 0; i < len(b); i += 4 {
			slices.Reverse(b[i : i+4])
		}
	}
	ip, _ := netip.AddrFromSlice(b)
	return netip.AddrPortFrom(ip, uint16(p)), nil
}
