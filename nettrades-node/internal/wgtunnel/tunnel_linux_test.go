// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

package wgtunnel

import (
	"net"
	"net/netip"
	"os"
	"os/exec"
	"syscall"
	"testing"

	"golang.zx2c4.com/wireguard/wgctrl"
	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"
)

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
