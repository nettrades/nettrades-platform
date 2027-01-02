// =============================================================================
// FILE: nettrades-node/internal/coordlink/localnet.go
// PURPOSE:
//
//	The connection to the Coordinator, and what to do on a Mac when there is
//	none (#101). macOS asks the person before a program that runs for them may
//	connect to other computers in the same network. Without a yes the system
//	says "no route to host", which sends people to look at their router. So the
//	message says where the permission is.
//
//	A program can't ask macOS for the answer that was given. An address that
//	isn't there has the same error, so this says "may".
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package coordlink

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"runtime"
	"syscall"
	"time"
)

func dialCoordinator(ctx context.Context, network, address string) (net.Conn, error) {
	d := net.Dialer{Timeout: 30 * time.Second, KeepAlive: 30 * time.Second}
	c, err := d.DialContext(ctx, network, address)
	return c, explain(runtime.GOOS, address, err)
}

// explain adds to an error of connecting to address what the person can do.
func explain(goos, address string, err error) error {
	if goos != "darwin" || !errors.Is(err, syscall.EHOSTUNREACH) {
		return err
	}
	// The permission is about the same network only. A name can be there.
	if host, _, serr := net.SplitHostPort(address); serr == nil {
		if a, perr := netip.ParseAddr(host); perr == nil && !a.IsPrivate() && !a.IsLinkLocalUnicast() {
			return err
		}
	}
	return fmt.Errorf("%w. macOS may not allow NETTRADES to connect to computers in your network: turn it on in System Settings, Privacy & Security, Local Network", err)
}
