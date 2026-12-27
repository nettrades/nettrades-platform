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
	"syscall"
	"testing"
	"time"

	"golang.zx2c4.com/wireguard/wgctrl"
	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgconf"
)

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

func TestCheckRefusesWhatLinuxCantDo(t *testing.T) {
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

// inOwnNetwork runs the test in a network of its own, where it may make
// interfaces and nothing of the computer's network can change: in a user
// namespace, or with sudo on a computer that doesn't allow those (Ubuntu 24.04).
func inOwnNetwork(t *testing.T) bool {
	t.Helper()
	const marker = "NETTRADES_TEST_OWN_NETWORK"
	if os.Getenv(marker) != "" {
		return true
	}
	if exec.Command("unshare", "-Urn", "ip", "link", "add", "x", "type", "wireguard").Run() == nil {
		cmd := exec.Command(os.Args[0], "-test.run=^"+t.Name()+"$", "-test.v")
		cmd.Env = append(os.Environ(), marker+"=1")
		cmd.SysProcAttr = &syscall.SysProcAttr{
			Cloneflags:  syscall.CLONE_NEWUSER | syscall.CLONE_NEWNET,
			UidMappings: []syscall.SysProcIDMap{{ContainerID: 0, HostID: os.Getuid(), Size: 1}},
			GidMappings: []syscall.SysProcIDMap{{ContainerID: 0, HostID: os.Getgid(), Size: 1}},
		}
		report(t, cmd)
		return false
	}
	report(t, exec.Command("sudo", "-n", "unshare", "-n", "env", marker+"=1", os.Args[0], "-test.run=^"+t.Name()+"$", "-test.v"))
	return false
}

func report(t *testing.T, cmd *exec.Cmd) {
	t.Helper()
	out, err := cmd.CombinedOutput()
	if err != nil || !strings.Contains(string(out), "--- PASS: "+t.Name()) {
		t.Fatalf("%v\n%s", err, out)
	}
}

func loopbackUp(t *testing.T) {
	t.Helper()
	r, err := openRoutes()
	if err != nil {
		t.Fatal(err)
	}
	defer r.Close()
	lo, err := net.InterfaceByName("lo")
	if err != nil {
		t.Fatal(err)
	}
	if err := r.up(lo.Index, lo.MTU); err != nil {
		t.Fatal(err)
	}
}

// coordinator makes the other end, an interface "coord" that listens.
func coordinator(t *testing.T, port int, node wgtypes.Key) wgtypes.Key {
	t.Helper()
	r, err := openRoutes()
	if err != nil {
		t.Fatal(err)
	}
	defer r.Close()
	index, err := r.create("coord")
	if err != nil {
		t.Fatal(err)
	}
	c, err := wgctrl.New()
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	key := newKey(t)
	err = c.ConfigureDevice("coord", wgtypes.Config{PrivateKey: &key, ListenPort: &port, Peers: []wgtypes.PeerConfig{{
		PublicKey: node, AllowedIPs: []net.IPNet{{IP: net.IPv4(10, 90, 0, 2).To4(), Mask: net.CIDRMask(32, 32)}},
	}}})
	if err != nil {
		t.Fatal(err)
	}
	if err := r.up(index, 1420); err != nil {
		t.Fatal(err)
	}
	return key.PublicKey()
}

// The whole life of a tunnel with the kernel's own WireGuard at both ends:
// it connects, follows a name to another address, and leaves nothing behind.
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
	i, err := net.InterfaceByName("nt-test")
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
	if _, err := net.InterfaceByName("nt-test"); err == nil {
		t.Error("the interface is still there")
	}
	if _, err := os.Stat(file); !errors.Is(err, os.ErrNotExist) {
		t.Error("the report is still there")
	}
}

// A route that is there already belongs to somebody else, and an interface
// that isn't a tunnel too. The attempt fails and leaves nothing.
func TestATunnelTakesNothingAway(t *testing.T) {
	if !inOwnNetwork(t) {
		return
	}
	loopbackUp(t)
	r, err := openRoutes()
	if err != nil {
		t.Fatal(err)
	}
	defer r.Close()
	lo, _ := net.InterfaceByName("lo")
	if err := r.route(lo.Index, netip.MustParsePrefix("10.90.0.0/24")); err != nil {
		t.Fatal(err)
	}
	c := conf(t)
	c.AllowedIPs = "10.90.0.0/24"
	if tunnel, err := Up(t.Context(), c, "nt-test"); err == nil {
		tunnel.Close()
		t.Error("another route was replaced")
	}
	if _, err := net.InterfaceByName("nt-test"); err == nil {
		t.Error("the interface is still there")
	}
	c.AllowedIPs = "10.91.0.0/24"
	if tunnel, err := Up(t.Context(), c, "lo"); err == nil {
		tunnel.Close()
		t.Error("another interface was replaced")
	}
	// One that an earlier run left behind is replaced.
	if _, err := r.create("nt-test"); err != nil {
		t.Fatal(err)
	}
	tunnel, err := Up(t.Context(), c, "nt-test")
	if err != nil {
		t.Fatal(err)
	}
	if err := tunnel.Close(); err != nil {
		t.Error(err)
	}
}
