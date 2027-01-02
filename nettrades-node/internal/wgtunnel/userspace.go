//go:build linux || darwin

// =============================================================================
// FILE: nettrades-node/internal/wgtunnel/userspace.go
// PURPOSE:
//   WireGuard inside this program, for a system whose kernel has none: macOS
//   (utun_darwin.go). It is the Go implementation of WireGuard's own makers
//   (golang.zx2c4.com/wireguard, MIT).
//
//   That library takes and gives its settings as text, in the format of
//   WireGuard's "cross-platform userspace" interface. It is used directly: no
//   socket is opened that another program could ask.
//
//   Linux doesn't use this. It is built there too, because it can then be
//   tested on every computer; the linker leaves it out of the program.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package wgtunnel

import (
	"encoding/hex"
	"errors"
	"fmt"
	"strconv"
	"strings"
	"time"

	"golang.zx2c4.com/wireguard/conn"
	"golang.zx2c4.com/wireguard/device"
	"golang.zx2c4.com/wireguard/tun"
	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"
)

type userspace struct {
	interfaceName string
	dev           *device.Device
}

// startUserspace runs WireGuard on an interface. It closes the interface when
// it fails.
func startUserspace(on tun.Device, c wgtypes.Config, logf func(string, ...any)) (*userspace, error) {
	name, err := on.Name()
	if err != nil {
		_ = on.Close()
		return nil, err
	}
	// Its errors only. What it says for finding faults names addresses.
	log := &device.Logger{Verbosef: device.DiscardLogf, Errorf: logf}
	u := &userspace{name, device.NewDevice(on, conn.NewDefaultBind(), log)}
	if err = u.configure(c); err == nil {
		err = u.dev.Up()
	}
	if err != nil {
		u.dev.Close()
		return nil, fmt.Errorf("the tunnel can't be configured: %w", err)
	}
	return u, nil
}

func (u *userspace) name() string { return u.interfaceName }

func (u *userspace) configure(c wgtypes.Config) error { return u.dev.IpcSet(settings(c)) }

func (u *userspace) device() (*wgtypes.Device, error) {
	select {
	case <-u.dev.Wait(): // it closed itself: the interface was taken away
		return nil, errors.New("WireGuard has ended")
	default:
	}
	text, err := u.dev.IpcGet()
	if err != nil {
		return nil, err
	}
	return reading(text)
}

func (u *userspace) close() error {
	u.dev.Close() // and the interface with it
	return nil
}

func hexKey(k wgtypes.Key) string { return hex.EncodeToString(k[:]) }

// settings is a configuration as the library reads it. Only what Up and
// followName use is written.
func settings(c wgtypes.Config) string {
	var b strings.Builder
	line := func(name, value string) { b.WriteString(name + "=" + value + "\n") }
	if c.PrivateKey != nil {
		line("private_key", hexKey(*c.PrivateKey))
	}
	if c.ListenPort != nil {
		line("listen_port", strconv.Itoa(*c.ListenPort))
	}
	if c.ReplacePeers {
		line("replace_peers", "true")
	}
	for _, p := range c.Peers {
		line("public_key", hexKey(p.PublicKey))
		if p.UpdateOnly {
			line("update_only", "true")
		}
		if p.PresharedKey != nil {
			line("preshared_key", hexKey(*p.PresharedKey))
		}
		if p.Endpoint != nil {
			line("endpoint", p.Endpoint.String())
		}
		if p.PersistentKeepaliveInterval != nil {
			line("persistent_keepalive_interval", strconv.Itoa(int(*p.PersistentKeepaliveInterval/time.Second)))
		}
		if p.ReplaceAllowedIPs {
			line("replace_allowed_ips", "true")
		}
		for _, n := range p.AllowedIPs {
			line("allowed_ip", n.String())
		}
	}
	return b.String()
}

// reading is what the library says of itself, as far as Status uses it.
func reading(text string) (*wgtypes.Device, error) {
	d := &wgtypes.Device{Type: wgtypes.Userspace}
	var p *wgtypes.Peer
	var sec, nsec int64
	done := func() {
		if p != nil && (sec != 0 || nsec != 0) {
			p.LastHandshakeTime = time.Unix(sec, nsec)
		}
		sec, nsec = 0, 0
	}
	for l := range strings.Lines(text) {
		name, value, ok := strings.Cut(strings.TrimSpace(l), "=")
		if !ok {
			continue
		}
		var err error
		switch name {
		case "private_key", "public_key":
			raw, herr := hex.DecodeString(value)
			key, kerr := wgtypes.NewKey(raw)
			if err = errors.Join(herr, kerr); err != nil {
				break
			}
			if name == "private_key" {
				d.PublicKey = key.PublicKey()
				break
			}
			done()
			d.Peers = append(d.Peers, wgtypes.Peer{PublicKey: key})
			p = &d.Peers[len(d.Peers)-1]
		case "last_handshake_time_sec", "last_handshake_time_nsec", "tx_bytes", "rx_bytes":
			var n int64
			if n, err = strconv.ParseInt(value, 10, 64); err != nil || p == nil {
				break
			}
			switch name {
			case "last_handshake_time_sec":
				sec = n
			case "last_handshake_time_nsec":
				nsec = n
			case "tx_bytes":
				p.TransmitBytes = n
			case "rx_bytes":
				p.ReceiveBytes = n
			}
		}
		if err != nil {
			// Without the value: it could be the key.
			return nil, fmt.Errorf("WireGuard says something unexpected about %s", name)
		}
	}
	done()
	return d, nil
}
