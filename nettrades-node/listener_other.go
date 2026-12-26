//go:build !linux

package main

// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

import (
	"net"
	"net/netip"
	"os"
	"time"
)

const startHint = "nettrades-node install"

// ownListener only says whether something listens on a. macOS and Windows
// have no file that names a listener's account; the Launcher talks to the
// NODE there in the same way.
func ownListener(a netip.AddrPort) (bool, error) {
	c, err := net.DialTimeout("tcp", a.String(), 2*time.Second)
	if err != nil {
		return false, os.ErrNotExist
	}
	c.Close()
	return true, nil
}
