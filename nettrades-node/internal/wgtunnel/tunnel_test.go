//go:build linux || darwin

// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

package wgtunnel

import (
	"context"
	"errors"
	"net"
	"net/netip"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgconf"
)

// These tests are for every system. Each has its own inOwnNetwork, loopbackUp
// and coordinator (tunnel_linux_test.go, tunnel_darwin_test.go).

func newKey(t *testing.T) wgtypes.Key {
	t.Helper()
	k, err := wgtypes.GeneratePrivateKey()
	if err != nil {
		t.Fatal(err)
	}
	return k
}

func conf(t *testing.T) wgconf.Config {
	return wgconf.Config{
		PrivateKey: newKey(t).String(), Address: "10.90.0.2/24", PeerPublicKey: newKey(t).PublicKey().String(),
		Endpoint: "127.0.0.1:51999", AllowedIPs: "10.90.0.0/24, fd90::/64",
	}
}

func TestCheckRefusesWhatCantBe(t *testing.T) {
	good := conf(t)
	if err := Check(good); err != nil {
		t.Fatal(err)
	}
	all := good
	all.AllowedIPs, all.FullTunnel = "0.0.0.0/0", true
	wide := good
	wide.AllowedIPs = "0.0.0.0/0"
	inside := good
	inside.Endpoint = "10.90.0.1:51820"
	for name, c := range map[string]wgconf.Config{"all": all, "wide": wide, "inside": inside} {
		if Check(c) == nil {
			t.Errorf("%s was accepted", name)
		}
	}
}

func TestTheAddressOfAName(t *testing.T) {
	answer := []netip.Addr{}
	c := conf(t)
	c.Endpoint = "coordinator.example:51820"
	tunnel := &Tunnel{conf: c, lookup: func(context.Context, string, string) ([]netip.Addr, error) { return answer, nil }}
	ask := func(addrs ...string) string {
		answer = answer[:0]
		for _, a := range addrs {
			answer = append(answer, netip.MustParseAddr(a))
		}
		u, err := tunnel.resolve(t.Context())
		if err != nil {
			return "error"
		}
		return u.String()
	}
	if got := ask("2001:db8::1", "203.0.113.5"); got != "203.0.113.5:51820" {
		t.Error("IPv4 first:", got)
	}
	tunnel.endpoint = net.UDPAddrFromAddrPort(netip.MustParseAddrPort("203.0.113.9:51820"))
	if got := ask("203.0.113.5", "203.0.113.9"); got != "203.0.113.9:51820" {
		t.Error("the one in use stays:", got)
	}
	if got := ask("203.0.113.5"); got != "203.0.113.5:51820" {
		t.Error("the new one:", got)
	}
	if got := ask("10.90.0.1"); got != "error" {
		t.Error("an address behind the tunnel:", got)
	}
	if got := ask(); got != "error" {
		t.Error("no address:", got)
	}
}

func report(t *testing.T, cmd *exec.Cmd) {
	t.Helper()
	out, err := cmd.CombinedOutput()
	if err != nil || !strings.Contains(string(out), "--- PASS: "+t.Name()) {
		t.Fatalf("%v\n%s", err, out)
	}
}

// The whole life of a tunnel, with the WireGuard of this system: it connects, follows a name to another address, and leaves nothing behind.
func TestATunnelConnectsAndGoesAway(t *testing.T) {
	if !inOwnNetwork(t) {
		return
	}
	loopbackUp(t)
	c := conf(t)
	mine, _ := wgtypes.ParseKey(c.PrivateKey)
	c.PeerPublicKey = coordinator(t, 51999, mine.PublicKey()).String()
	c.Endpoint, c.PersistentKeepalive = "coordinator.example:51999", 1
	// At first the name leads to an address nobody can reach.
	var at atomic.Value
	at.Store("192.0.2.1")
	lookup := func(context.Context, string, string) ([]netip.Addr, error) {
		return []netip.Addr{netip.MustParseAddr(at.Load().(string))}, nil
	}
	tunnel, err := up(t.Context(), c, "nt-test", lookup)
	if err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(t.TempDir(), "status.json")
	ctx, stop := context.WithCancel(t.Context())
	ready, ended := make(chan struct{}), make(chan error, 1)
	go func() {
		ended <- tunnel.keep(ctx, file, 100*time.Millisecond, func() { close(ready) }, t.Logf)
	}()
	<-ready
	s, err := ReadStatus(file, true, time.Now())
	if err != nil || !s.Running || s.Connected || s.PublicKey != mine.PublicKey().String() {
		t.Fatalf("before the Coordinator answers: %+v %v", s, err)
	}
	text, _ := os.ReadFile(file)
	if strings.Contains(string(text), c.PrivateKey) {
		t.Fatal("the report holds the private key")
	}
	at.Store("127.0.0.1")
	for deadline := time.Now().Add(20 * time.Second); !s.Connected; time.Sleep(50 * time.Millisecond) {
		if time.Now().After(deadline) {
			t.Fatalf("no connection: %+v", s)
		}
		if s, err = ReadStatus(file, true, time.Now()); err != nil {
			t.Fatal(err)
		}
	}
	if s.Endpoint != "127.0.0.1:51999" || s.LastHandshake == nil {
		t.Errorf("%+v", s)
	}
	name := tunnel.on.name()
	i, err := net.InterfaceByName(name)
	if err != nil {
		t.Fatal(err)
	}
	addrs, _ := i.Addrs()
	found := false
	for _, a := range addrs {
		found = found || a.String() == "10.90.0.2/32"
	}
	if !found || i.MTU != defaultMTU {
		t.Errorf("addresses %v, MTU %d", addrs, i.MTU)
	}
	stop()
	if err := <-ended; err != nil {
		t.Error(err)
	}
	if _, err := net.InterfaceByName(name); err == nil {
		t.Error("the interface is still there")
	}
	if _, err := os.Stat(file); !errors.Is(err, os.ErrNotExist) {
		t.Error("the report is still there")
	}
}
