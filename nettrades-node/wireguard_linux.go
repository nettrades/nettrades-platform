// =============================================================================
// FILE: nettrades-node/wireguard_linux.go
// PURPOSE:
//   The service of the tunnel on Linux (wireguard_unix.go): a systemd service
//   that only has the right to change the network.
//
// FILES (root only, but for the last):
//   /etc/nettrades/wireguard/private.key   this computer's key. It never leaves
//                                          the computer and is never shown.
//   /etc/nettrades/wireguard/tunnel.json   the checked configuration
//   /opt/nettrades/wireguard/nettrades-node  the program the service runs: a
//                                          copy that only root can change
//   /run/nettrades-wireguard/status.json   how the connection is; no secret
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package main

import (
	"context"
	"errors"
	"fmt"
	"net"
	"os"
	"strings"
	"time"
)

const wireguardUnit = "nettrades-wireguard.service"

// Where it all is. Tests use their own places.
var (
	wireguardDir        = "/etc/nettrades/wireguard"
	wireguardProgramDir = "/opt/nettrades/wireguard"
	wireguardUnitPath   = "/etc/systemd/system/" + wireguardUnit
	wireguardStatusFile = "/run/nettrades-wireguard/status.json"
)

// wireguardWhy is the command that shows why the tunnel isn't running.
const wireguardWhy = "journalctl -u nettrades-wireguard -n 20"

// The service has one right, CAP_NET_ADMIN, and sees none of the person's
// files. Type=notify: it counts as started once the tunnel is up, so a service
// that needs the tunnel can wait for it.
const wireguardUnitText = `# Written by: nettrades-node wireguard install
[Unit]
Description=NETTRADES encrypted connection to the Coordinator (WireGuard)
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
Type=notify
ExecStart=%s wireguard run
Restart=always
RestartSec=10
RuntimeDirectory=nettrades-wireguard
RuntimeDirectoryMode=0755
UMask=0077

CapabilityBoundingSet=CAP_NET_ADMIN
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectClock=yes
ProtectControlGroups=yes
ProtectHostname=yes
ProtectKernelLogs=yes
ProtectKernelTunables=yes
RestrictAddressFamilies=AF_NETLINK AF_INET AF_INET6 AF_UNIX
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service
SystemCallErrorNumber=EPERM

[Install]
WantedBy=multi-user.target
`

func wireguardSystemctl(args ...string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	if out, err := systemctl(ctx, args...); err != nil {
		return fmt.Errorf("systemctl %s: %v %s(see: %s)", strings.Join(args, " "), err, out, wireguardWhy)
	}
	return nil
}

// wireguardStartNew makes the service for this program and starts it again.
func wireguardStartNew(program string) error {
	if err := os.WriteFile(wireguardUnitPath, fmt.Appendf(nil, wireguardUnitText, program), 0o644); err != nil {
		return err
	}
	for _, a := range [][]string{{"daemon-reload"}, {"enable", wireguardUnit}, {"restart", wireguardUnit}} {
		if err := wireguardSystemctl(a...); err != nil {
			return err
		}
	}
	return nil
}

func wireguardTurn(on bool) error {
	if on {
		return wireguardSystemctl("start", wireguardUnit)
	}
	return wireguardSystemctl("stop", wireguardUnit)
}

func wireguardRemoveService() error {
	if wireguardInstalled() {
		if err := wireguardSystemctl("disable", "--now", wireguardUnit); err != nil {
			return err
		}
	}
	if err := os.Remove(wireguardUnitPath); err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	return wireguardSystemctl("daemon-reload")
}

// wireguardPlace: systemd makes the folder for the report (RuntimeDirectory).
func wireguardPlace() error { return nil }

// wireguardUp says that the service is ready (sd_notify).
func wireguardUp() error {
	name := os.Getenv("NOTIFY_SOCKET")
	if name == "" {
		return nil
	}
	c, err := net.DialUnix("unixgram", nil, &net.UnixAddr{Name: name, Net: "unixgram"})
	if err != nil {
		return nil
	}
	defer c.Close()
	_, _ = c.Write([]byte("READY=1"))
	return nil
}
