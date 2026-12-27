// =============================================================================
// FILE: nettrades-node/internal/wgtunnel/tunnel_linux.go
// PURPOSE:
//   The encrypted connection from a NODE to its Coordinator on Linux, with
//   the WireGuard that is in the kernel (ADR-009, #101).
//
//   Run() makes the network interface, connects it, and stays: it reports how
//   the connection is, and looks the Coordinator's name up again when no
//   answer comes, because the address behind a name can change. When it ends,
//   the interface goes away.
//
//   It fails rather than work without protection. There is no other way to
//   connect here, and a kernel without WireGuard is an error with its reason.
//   The tunnel carries only the Coordinator's private network. A
//   configuration for all of the computer's traffic is refused.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package wgtunnel

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"os"
	"strconv"
	"strings"
	"time"

	"golang.zx2c4.com/wireguard/wgctrl"
	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgconf"
)

// Interface is the name of the tunnel's network interface.
const Interface = "nettrades"

const (
	defaultMTU = 1420
	// A NODE is usually behind a router, which forgets a connection that is
	// quiet. The Coordinator must reach it at any time.
	defaultKeepalive = 25
	// WireGuard renews its keys every two minutes while something is sent, and
	// the keepalive sends something. After three, nobody is there.
	silence = 3 * time.Minute
)

// Tunnel is a configured interface.
type Tunnel struct {
	name     string
	index    int
	conf     wgconf.Config
	peer     wgtypes.Key
	endpoint *net.UDPAddr
	wg       *wgctrl.Client
	// lookup is net.DefaultResolver's; tests have their own.
	lookup func(ctx context.Context, network, host string) ([]netip.Addr, error)
}

func split(v string) []string {
	var out []string
	for _, p := range strings.Split(v, ",") {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

// Check says why this computer can't use a configuration, or nil. It changes
// nothing.
func Check(c wgconf.Config) error {
	all := c.FullTunnel
	for _, s := range split(c.AllowedIPs) {
		p, err := netip.ParsePrefix(s)
		all = all || (err == nil && p.Bits() == 0)
	}
	if all {
		return errors.New("on Linux the tunnel carries only the Coordinator's network, not all of the computer's traffic: AllowedIPs must name that network")
	}
	if err := c.Validate(); err != nil {
		return err
	}
	host, _, _ := net.SplitHostPort(c.Endpoint)
	if a, err := netip.ParseAddr(host); err == nil {
		return outside(c, a)
	}
	return nil
}

// outside refuses an endpoint inside the tunnel's own network: the packets
// that make the tunnel would have to go through it.
func outside(c wgconf.Config, a netip.Addr) error {
	for _, s := range split(c.AllowedIPs) {
		if p, err := netip.ParsePrefix(s); err == nil && p.Masked().Contains(a.Unmap()) {
			return fmt.Errorf("the endpoint %s is inside the network behind the tunnel (%s), so it can't be reached", a, p)
		}
	}
	return nil
}

func (t *Tunnel) resolve(ctx context.Context) (*net.UDPAddr, error) {
	host, port, err := net.SplitHostPort(t.conf.Endpoint)
	if err != nil {
		return nil, err
	}
	n, err := strconv.ParseUint(port, 10, 16)
	if err != nil {
		return nil, err
	}
	addrs := []netip.Addr{}
	if a, err := netip.ParseAddr(host); err == nil {
		addrs = append(addrs, a)
	} else {
		ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
		defer cancel()
		if addrs, err = t.lookup(ctx, "ip", host); err != nil || len(addrs) == 0 {
			return nil, fmt.Errorf("the Coordinator's name %s has no address: %v", host, err)
		}
	}
	// The address in use, if it is still one of them; then IPv4 first.
	best := addrs[0].Unmap()
	for _, a := range addrs {
		a = a.Unmap()
		if t.endpoint != nil && t.endpoint.IP.Equal(a.AsSlice()) {
			best = a
			break
		}
		if a.Is4() && !best.Is4() {
			best = a
		}
	}
	if err := outside(t.conf, best); err != nil {
		return nil, err
	}
	return net.UDPAddrFromAddrPort(netip.AddrPortFrom(best, uint16(n))), nil
}

// Up makes the interface name for a configuration. When a step fails, nothing
// of it stays.
func Up(ctx context.Context, c wgconf.Config, name string) (*Tunnel, error) {
	return up(ctx, c, name, net.DefaultResolver.LookupNetIP)
}

func up(ctx context.Context, c wgconf.Config, name string, lookup func(context.Context, string, string) ([]netip.Addr, error)) (_ *Tunnel, err error) {
	if err := Check(c); err != nil {
		return nil, err
	}
	t := &Tunnel{name: name, conf: c, lookup: lookup}
	if t.endpoint, err = t.resolve(ctx); err != nil {
		return nil, err
	}
	private, err := wgtypes.ParseKey(c.PrivateKey)
	if err != nil {
		return nil, errors.New("the private key is not a WireGuard key")
	}
	if t.peer, err = wgtypes.ParseKey(c.PeerPublicKey); err != nil {
		return nil, errors.New("the Coordinator's public key is not a WireGuard key")
	}
	keepalive := time.Duration(c.PersistentKeepalive) * time.Second
	if keepalive == 0 {
		keepalive = defaultKeepalive * time.Second
	}
	peer := wgtypes.PeerConfig{
		PublicKey: t.peer, Endpoint: t.endpoint, PersistentKeepaliveInterval: &keepalive, ReplaceAllowedIPs: true,
	}
	if c.PresharedKey != "" {
		k, err := wgtypes.ParseKey(c.PresharedKey)
		if err != nil {
			return nil, errors.New("the preshared key is not a WireGuard key")
		}
		peer.PresharedKey = &k
	}
	var networks []netip.Prefix
	for _, s := range split(c.AllowedIPs) {
		p := netip.MustParsePrefix(s).Masked() // Check has parsed it
		networks = append(networks, p)
		peer.AllowedIPs = append(peer.AllowedIPs, net.IPNet{IP: p.Addr().AsSlice(), Mask: net.CIDRMask(p.Bits(), p.Addr().BitLen())})
	}

	if t.wg, err = wgctrl.New(); err != nil {
		return nil, err
	}
	r, err := openRoutes()
	if err != nil {
		_ = t.wg.Close()
		return nil, err
	}
	defer r.Close()
	if err := t.clearOld(r); err != nil {
		_ = t.wg.Close()
		return nil, err
	}
	if t.index, err = r.create(name); err != nil {
		_ = t.wg.Close()
		return nil, err
	}
	defer func() {
		if err != nil {
			_ = r.remove(t.index)
			_ = t.wg.Close()
		}
	}()
	err = t.wg.ConfigureDevice(name, wgtypes.Config{PrivateKey: &private, ReplacePeers: true, Peers: []wgtypes.PeerConfig{peer}})
	if err != nil {
		return nil, fmt.Errorf("the tunnel can't be configured: %w", err)
	}
	mtu := c.MTU
	if mtu == 0 {
		mtu = defaultMTU
	}
	for _, s := range split(c.Address) {
		if err = r.address(t.index, netip.MustParsePrefix(s).Addr().Unmap()); err != nil {
			return nil, fmt.Errorf("the address %s can't be set: %w", s, err)
		}
	}
	if err = r.up(t.index, mtu); err != nil {
		return nil, fmt.Errorf("the interface %s can't be started: %w", name, err)
	}
	for _, p := range networks {
		if err = r.route(t.index, p); err != nil {
			return nil, err
		}
	}
	return t, nil
}

// clearOld removes an interface of this name that an earlier run left behind.
// Anything that isn't WireGuard belongs to somebody else and stays.
func (t *Tunnel) clearOld(r routes) error {
	i, err := net.InterfaceByName(t.name)
	if err != nil {
		return nil // there is none
	}
	if _, err := t.wg.Device(t.name); err != nil {
		return fmt.Errorf("this computer has a network interface %s that isn't a WireGuard tunnel", t.name)
	}
	return r.remove(i.Index)
}

// Close removes the interface, and its addresses and routes with it.
func (t *Tunnel) Close() error {
	defer t.wg.Close()
	r, err := openRoutes()
	if err != nil {
		return err
	}
	defer r.Close()
	return r.remove(t.index)
}

// Status asks the kernel how the connection is.
func (t *Tunnel) Status(now time.Time) (Status, error) {
	s := Status{
		Installed: true, Running: true, State: "running",
		Address: t.conf.Address, Endpoint: t.endpoint.String(), Network: t.conf.AllowedIPs, UpdatedAt: now.UTC(),
	}
	if t.conf.DNS != "" {
		s.Note = "The configuration names a DNS server. It isn't used on Linux: names are looked up as before."
	}
	d, err := t.wg.Device(t.name)
	if err != nil {
		return s, fmt.Errorf("the interface %s is gone: %w", t.name, err)
	}
	s.PublicKey = d.PublicKey.String()
	for _, p := range d.Peers {
		if p.PublicKey != t.peer {
			continue
		}
		s.ReceivedBytes, s.SentBytes = p.ReceiveBytes, p.TransmitBytes
		if !p.LastHandshakeTime.IsZero() {
			last := p.LastHandshakeTime.UTC()
			s.LastHandshake = &last
			s.Connected = now.Sub(last) < silence
		}
	}
	return s, nil
}

// followName looks the Coordinator's name up again and tells the kernel when
// it has another address now. It returns that address, or "".
func (t *Tunnel) followName(ctx context.Context) (string, error) {
	a, err := t.resolve(ctx)
	if err != nil || (a.IP.Equal(t.endpoint.IP) && a.Port == t.endpoint.Port) {
		return "", err
	}
	err = t.wg.ConfigureDevice(t.name, wgtypes.Config{Peers: []wgtypes.PeerConfig{{PublicKey: t.peer, UpdateOnly: true, Endpoint: a}}})
	if err != nil {
		return "", err
	}
	t.endpoint = a
	return a.String(), nil
}

// Run keeps a tunnel until ctx ends. ready is called once it is up; statusFile
// gets a report every few seconds.
func Run(ctx context.Context, c wgconf.Config, statusFile string, ready func(), logf func(string, ...any)) error {
	t, err := Up(ctx, c, Interface)
	if err != nil {
		return err
	}
	return t.keep(ctx, statusFile, 3*time.Second, ready, logf)
}

func (t *Tunnel) keep(ctx context.Context, statusFile string, every time.Duration, ready func(), logf func(string, ...any)) (err error) {
	defer func() {
		_ = os.Remove(statusFile)
		if e := t.Close(); err == nil && e != nil && !errors.Is(e, os.ErrNotExist) {
			err = e
		}
	}()
	logf("the tunnel %s is up: %s through %s", t.name, t.conf.AllowedIPs, t.endpoint)
	connected, asked := false, time.Now()
	tick := time.NewTicker(every)
	defer tick.Stop()
	for first := true; ; first = false {
		now := time.Now()
		s, err := t.Status(now)
		if err != nil {
			return err
		}
		if err := writeStatus(statusFile, s); err != nil {
			return fmt.Errorf("the report can't be written: %w", err)
		}
		if first {
			ready()
		}
		if s.Connected != connected {
			connected = s.Connected
			if connected {
				logf("connected: the Coordinator answers")
			} else {
				logf("no answer from the Coordinator at %s for %s. Trying again all the time", t.endpoint, silence)
			}
		}
		if !connected && now.Sub(asked) > 10*every {
			asked = now
			if a, err := t.followName(ctx); err != nil {
				logf("%v", err)
			} else if a != "" {
				logf("the Coordinator has a new address: %s", a)
			}
		}
		select {
		case <-ctx.Done():
			return nil
		case <-tick.C:
		}
	}
}
