// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

package wgtunnel

import (
	"net"
	"net/netip"
	"os"
	"os/exec"
	"strings"
	"testing"
	"time"

	"golang.zx2c4.com/wireguard/tun/tuntest"
	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"
)

// inOwnNetwork runs the test as root. macOS has no separate network to test
// in, so it changes the computer's own for some seconds: a runner that is thrown
// away sets NETTRADES_TEST_TUNNEL.
func inOwnNetwork(t *testing.T) bool {
	t.Helper()
	const marker = "NETTRADES_TEST_TUNNEL"
	switch {
	case os.Getenv(marker) == "":
		t.Skip("it makes network interfaces on this Mac: set " + marker + "=1, where sudo needs no password")
	case os.Geteuid() == 0:
		return true
	}
	report(t, exec.Command("sudo", "-n", marker+"=1", os.Args[0], "-test.run=^"+t.Name()+"$", "-test.v"))
	return false
}

func loopbackUp(*testing.T) {} // it always is

// arrives is what comes out of the Coordinator's end.
var arrives chan []byte

// coordinator is the other end, in this program.
func coordinator(t *testing.T, port int, node wgtypes.Key) wgtypes.Key {
	t.Helper()
	key, end := newKey(t), tuntest.NewChannelTUN()
	u, err := startUserspace(end.TUN(), wgtypes.Config{PrivateKey: &key, ListenPort: &port, ReplacePeers: true, Peers: []wgtypes.PeerConfig{
		{PublicKey: node, AllowedIPs: []net.IPNet{prefix("10.90.0.2/32"), prefix("fd90::2/128")}},
	}}, t.Logf)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = u.close() })
	arrives = end.Inbound
	return key.PublicKey()
}

// What a program sends to the Coordinator's network goes through the tunnel,
// for both kinds of addresses, and nothing else does.
func TestWhatGoesThroughTheTunnel(t *testing.T) {
	if !inOwnNetwork(t) {
		return
	}
	c := conf(t)
	mine, _ := wgtypes.ParseKey(c.PrivateKey)
	c.PeerPublicKey = coordinator(t, 51999, mine.PublicKey()).String()
	c.Address = "10.90.0.2/24, fd90::2/64"
	tunnel, err := Up(t.Context(), c, "")
	if err != nil {
		t.Fatal(err)
	}
	defer tunnel.Close()
	for _, to := range []string{"10.90.0.1", "fd90::1"} {
		out, err := net.Dial("udp", net.JoinHostPort(to, "9"))
		if err != nil {
			t.Fatal(err)
		}
		if _, err := out.Write([]byte("hello " + to)); err != nil {
			t.Fatal(err)
		}
		_ = out.Close()
		for found := false; !found; {
			select {
			case packet := <-arrives: // there can be others, which macOS sends by itself
				found = strings.Contains(string(packet), "hello "+to)
			case <-time.After(20 * time.Second):
				t.Fatalf("nothing arrived at %s", to)
			}
		}
	}
	said, err := macTool("/sbin/route", "-n", "get", "203.0.113.5")
	if err == nil && strings.Contains(said, "interface: "+tunnel.on.name()) {
		t.Errorf("other traffic goes through the tunnel:\n%s", said)
	}
}

// A route that is there already belongs to somebody else. The attempt fails and
// leaves nothing.
func TestATunnelTakesNothingAway(t *testing.T) {
	if !inOwnNetwork(t) {
		return
	}
	taken := netip.MustParsePrefix("10.90.0.0/24")
	if err := macRoute("lo0", taken); err != nil {
		t.Fatal(err)
	}
	defer func() { _, _ = macTool("/sbin/route", "-q", "-n", "delete", "-inet", taken.String()) }()
	count := func() int {
		all, err := net.Interfaces()
		if err != nil {
			t.Fatal(err)
		}
		return len(all)
	}
	before := count()
	tunnel, err := Up(t.Context(), conf(t), "")
	if err == nil {
		tunnel.Close()
		t.Fatal("another route was replaced")
	}
	if !strings.Contains(err.Error(), "already has a way") {
		t.Error(err)
	}
	if after := count(); after != before {
		t.Errorf("%d interfaces before, %d after", before, after)
	}
	said, err := macTool("/sbin/route", "-n", "get", "10.90.0.1")
	if err != nil || !strings.Contains(said, "interface: lo0") {
		t.Errorf("the route that was there: %v\n%s", err, said)
	}
}
