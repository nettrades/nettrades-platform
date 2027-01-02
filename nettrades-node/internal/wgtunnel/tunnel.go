//go:build linux || darwin

// =============================================================================
// FILE: nettrades-node/internal/wgtunnel/tunnel.go
// PURPOSE:
//   The encrypted connection from a NODE to its Coordinator on Linux and macOS
//   (ADR-009, #101). What the two do differently is behind carrier: Linux has
//   WireGuard in its kernel (kernel_linux.go); macOS hasn't, so there it runs
//   in this program (userspace.go, utun_darwin.go).
//
//   Run() makes the network interface, connects it, and stays: it reports how
//   the connection is, and looks the Coordinator's name up again when no
//   answer comes, because the address behind a name can change. When it ends,
//   the interface goes away.
//
//   It fails rather than work without protection. There is no other way to
//   connect here, and a computer that can't do it is an error with its reason.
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

// carrier is a WireGuard interface of this computer, connected and with its
// addresses and routes. Each system makes its own, with open().
type carrier interface {
	// name is that of the interface.
	name() string
	configure(wgtypes.Config) error
	device() (*wgtypes.Device, error)
	// close removes the interface, and its addresses and routes with it.
	close() error
}

// wanted is what open() makes.
type wanted struct {
	name      string // where the system lets it have one
	wireguard wgtypes.Config
	mtu       int
	addresses []netip.Addr   // for the interface alone
	networks  []netip.Prefix // what goes through it
}

// Tunnel is a configured interface.
type Tunnel struct {
	on       carrier
	conf     wgconf.Config
	peer     wgtypes.Key
	endpoint *net.UDPAddr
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
		return errors.New("the tunnel carries only the Coordinator's network, not all of the computer's traffic: AllowedIPs must name that network")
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
	t := &Tunnel{conf: c, lookup: lookup}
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

	w := wanted{name: name, mtu: c.MTU, networks: networks,
		wireguard: wgtypes.Config{PrivateKey: &private, ReplacePeers: true, Peers: []wgtypes.PeerConfig{peer}}}
	if w.mtu == 0 {
		w.mtu = defaultMTU
	}
	for _, s := range split(c.Address) {
		w.addresses = append(w.addresses, netip.MustParsePrefix(s).Addr().Unmap())
	}
	if t.on, err = open(w); err != nil {
		return nil, err
	}
	return t, nil
}

// Close removes the interface, and its addresses and routes with it.
func (t *Tunnel) Close() error { return t.on.close() }

// Status says how the connection is.
func (t *Tunnel) Status(now time.Time) (Status, error) {
	s := Status{
		Installed: true, Running: true, State: "running",
		Address: t.conf.Address, Endpoint: t.endpoint.String(), Network: t.conf.AllowedIPs, UpdatedAt: now.UTC(),
	}
	if t.conf.DNS != "" {
		s.Note = "The configuration names a DNS server. It isn't used: names are looked up as before."
	}
	d, err := t.on.device()
	if err != nil {
		return s, fmt.Errorf("the interface %s is gone: %w", t.on.name(), err)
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

// followName looks the Coordinator's name up again and tells WireGuard
// when it has another address now. It returns that address, or "".
func (t *Tunnel) followName(ctx context.Context) (string, error) {
	a, err := t.resolve(ctx)
	if err != nil || (a.IP.Equal(t.endpoint.IP) && a.Port == t.endpoint.Port) {
		return "", err
	}
	err = t.on.configure(wgtypes.Config{Peers: []wgtypes.PeerConfig{{PublicKey: t.peer, UpdateOnly: true, Endpoint: a}}})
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
	logf("the tunnel %s is up: %s through %s", t.on.name(), t.conf.AllowedIPs, t.endpoint)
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
