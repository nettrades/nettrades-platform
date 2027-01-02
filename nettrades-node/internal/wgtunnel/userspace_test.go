//go:build linux || darwin

// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

package wgtunnel

import (
	"net"
	"net/netip"
	"strings"
	"testing"
	"time"

	"golang.zx2c4.com/wireguard/tun/tuntest"
	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"
)

func prefix(s string) net.IPNet {
	p := netip.MustParsePrefix(s)
	return net.IPNet{IP: p.Addr().AsSlice(), Mask: net.CIDRMask(p.Bits(), p.Addr().BitLen())}
}

// WireGuard in this program, at both ends, with interfaces that only exist
// here. So it needs no rights and runs on every computer, though only macOS
// uses it.
func TestWireGuardInThisProgram(t *testing.T) {
	mine, theirs, shared := newKey(t), newKey(t), newKey(t)
	here, there := tuntest.NewChannelTUN(), tuntest.NewChannelTUN()
	port, wrong, soon := 51998, net.UDPAddr{IP: net.IPv4(127, 0, 0, 1), Port: 1}, time.Second

	far, err := startUserspace(there.TUN(), wgtypes.Config{PrivateKey: &theirs, ListenPort: &port, ReplacePeers: true, Peers: []wgtypes.PeerConfig{
		{PublicKey: mine.PublicKey(), PresharedKey: &shared, AllowedIPs: []net.IPNet{prefix("10.90.0.2/32")}},
	}}, t.Logf)
	if err != nil {
		t.Fatal(err)
	}
	defer far.close()
	near, err := startUserspace(here.TUN(), wgtypes.Config{PrivateKey: &mine, ReplacePeers: true, Peers: []wgtypes.PeerConfig{
		{PublicKey: theirs.PublicKey(), PresharedKey: &shared, Endpoint: &wrong, PersistentKeepaliveInterval: &soon,
			ReplaceAllowedIPs: true, AllowedIPs: []net.IPNet{prefix("10.90.0.0/24"), prefix("fd90::/64")}},
	}}, t.Logf)
	if err != nil {
		t.Fatal(err)
	}
	d, err := near.device()
	if err != nil || d.PublicKey != mine.PublicKey() || len(d.Peers) != 1 || d.Peers[0].PublicKey != theirs.PublicKey() || !d.Peers[0].LastHandshakeTime.IsZero() {
		t.Fatalf("before: %+v %v", d, err)
	}

	// The Coordinator has a new address, and everything else stays.
	right := net.UDPAddr{IP: wrong.IP, Port: port}
	if err := near.configure(wgtypes.Config{Peers: []wgtypes.PeerConfig{{PublicKey: theirs.PublicKey(), UpdateOnly: true, Endpoint: &right}}}); err != nil {
		t.Fatal(err)
	}
	ping := tuntest.Ping(netip.MustParseAddr("10.90.0.1"), netip.MustParseAddr("10.90.0.2"))
	here.Outbound <- ping
	select {
	case got := <-there.Inbound:
		if string(got) != string(ping) {
			t.Error("something else arrived")
		}
	case <-time.After(20 * time.Second):
		t.Fatal("nothing arrived")
	}
	d, err = near.device()
	if err != nil || len(d.Peers) != 1 || time.Since(d.Peers[0].LastHandshakeTime) > time.Minute || d.Peers[0].TransmitBytes == 0 || d.Peers[0].ReceiveBytes == 0 {
		t.Errorf("after: %+v %v", d, err)
	}

	if err := near.close(); err != nil {
		t.Error(err)
	}
	if _, err := near.device(); err == nil {
		t.Error("one that has ended says it is there")
	}
}

func TestAReadingThatCantBeUnderstoodShowsNoKey(t *testing.T) {
	secret := strings.Repeat("ab", 20)
	for _, text := range []string{"private_key=" + secret, "public_key=" + secret, "rx_bytes=" + secret} {
		if _, err := reading("public_key=" + hexKey(newKey(t)) + "\n" + text + "\n"); err == nil || strings.Contains(err.Error(), secret) {
			t.Error(err)
		}
	}
}
