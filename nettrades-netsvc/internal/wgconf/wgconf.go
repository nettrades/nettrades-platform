// =============================================================================
// FILE: nettrades-netsvc/internal/wgconf/wgconf.go
// PURPOSE:
//   Validates a WireGuard tunnel configuration received over the daemon API
//   (POST /v1/wireguard/install) BEFORE it is rendered into a wg-quick file.
//   The renderer writes "Key = value" lines; without validation a value with
//   a newline could inject extra directives (for example PostUp = <command>)
//   into the file the tunnel service reads. Every field is checked against
//   its exact grammar; anything else is refused.
//   Unless the person opts in to a full tunnel (FullTunnel), the tunnel may
//   only route private overlay ranges and use a DNS server on that overlay.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package wgconf

import (
	"encoding/base64"
	"fmt"
	"net"
	"net/netip"
	"regexp"
	"strconv"
	"strings"
)

// Config is the JSON body of POST /v1/wireguard/install.
type Config struct {
	PrivateKey          string `json:"private_key"`
	Address             string `json:"address"`         // "10.8.0.2/32[, fd00::2/128]"
	DNS                 string `json:"dns,omitempty"`   // "10.8.0.1[, 1.1.1.1]"
	MTU                 int    `json:"mtu,omitempty"`   // 0 = default
	PeerPublicKey       string `json:"peer_public_key"` // server key
	PresharedKey        string `json:"preshared_key,omitempty"`
	Endpoint            string `json:"endpoint"`    // "vpn.example.com:51820"
	AllowedIPs          string `json:"allowed_ips"` // "10.8.0.0/24"
	PersistentKeepalive int    `json:"persistent_keepalive,omitempty"`

	// FullTunnel is the person's explicit choice to send all traffic through
	// the tunnel. When false (the default), AllowedIPs must stay inside
	// private overlay ranges and DNS must be a server on that overlay. The
	// Launcher sets this only from its own local setting, never from a
	// configuration received from a Coordinator.
	FullTunnel bool `json:"full_tunnel,omitempty"`
}

func key(name, v string, optional bool) error {
	if v == "" && optional {
		return nil
	}
	b, err := base64.StdEncoding.DecodeString(v)
	if err != nil || len(b) != 32 || len(v) != 44 {
		return fmt.Errorf("%s must be a base64 WireGuard key", name)
	}
	return nil
}

func list(v string) []string {
	var out []string
	for _, p := range strings.Split(v, ",") {
		out = append(out, strings.TrimSpace(p))
	}
	return out
}

func prefixes(name, v string, optional bool) error {
	if v == "" {
		if optional {
			return nil
		}
		return fmt.Errorf("%s is required", name)
	}
	for _, p := range list(v) {
		if _, err := netip.ParsePrefix(p); err != nil {
			return fmt.Errorf("%s: %q is not an address/prefix", name, p)
		}
	}
	return nil
}

// overlayRanges are the private address ranges a Coordinator overlay network
// may use: RFC 1918, shared address space (RFC 6598) and IPv6 unique local
// addresses (RFC 4193). Without FullTunnel every AllowedIPs prefix must sit
// inside one of these, so the tunnel cannot take over the machine's internet
// traffic.
var overlayRanges = []netip.Prefix{
	netip.MustParsePrefix("10.0.0.0/8"),
	netip.MustParsePrefix("172.16.0.0/12"),
	netip.MustParsePrefix("192.168.0.0/16"),
	netip.MustParsePrefix("100.64.0.0/10"),
	netip.MustParsePrefix("fc00::/7"),
}

// inOverlayRange reports whether the whole prefix p lies inside one of
// overlayRanges. A prefix wider than the range (for example 0.0.0.0/1) is
// not inside it even though its first address is.
func inOverlayRange(p netip.Prefix) bool {
	for _, r := range overlayRanges {
		if r.Addr().Is4() == p.Addr().Is4() && p.Bits() >= r.Bits() && r.Contains(p.Addr()) {
			return true
		}
	}
	return false
}

// overlayOnly checks the routing rules that apply when FullTunnel is off:
// each AllowedIPs prefix is inside a private overlay range, and each DNS
// server is inside one of those AllowedIPs prefixes, so name lookups go to
// the Coordinator's network and nowhere else. The values have already been
// parsed successfully by Validate.
func (c Config) overlayOnly() error {
	var routed []netip.Prefix
	for _, s := range list(c.AllowedIPs) {
		p, _ := netip.ParsePrefix(s)
		p = p.Masked()
		if !inOverlayRange(p) {
			return fmt.Errorf("allowed_ips: %q is outside the private overlay ranges; set full_tunnel to route it", s)
		}
		routed = append(routed, p)
	}
	if c.DNS == "" {
		return nil
	}
	for _, s := range list(c.DNS) {
		a, _ := netip.ParseAddr(s)
		ok := false
		for _, p := range routed {
			if p.Contains(a) {
				ok = true
				break
			}
		}
		if !ok {
			return fmt.Errorf("dns: %q is not inside allowed_ips; set full_tunnel to use it", s)
		}
	}
	return nil
}

var hostRE = regexp.MustCompile(`^[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?)*$`)

// Validate checks every field. It returns the first problem found.
func (c Config) Validate() error {
	if err := key("private_key", c.PrivateKey, false); err != nil {
		return err
	}
	if err := key("peer_public_key", c.PeerPublicKey, false); err != nil {
		return err
	}
	if err := key("preshared_key", c.PresharedKey, true); err != nil {
		return err
	}
	if err := prefixes("address", c.Address, false); err != nil {
		return err
	}
	if err := prefixes("allowed_ips", c.AllowedIPs, false); err != nil {
		return err
	}
	if c.DNS != "" {
		for _, d := range list(c.DNS) {
			if _, err := netip.ParseAddr(d); err != nil {
				return fmt.Errorf("dns: %q is not an IP address", d)
			}
		}
	}
	host, port, err := net.SplitHostPort(c.Endpoint)
	if err != nil {
		return fmt.Errorf("endpoint must be host:port")
	}
	if n, err := strconv.Atoi(port); err != nil || n < 1 || n > 65535 {
		return fmt.Errorf("endpoint port must be 1-65535")
	}
	if _, err := netip.ParseAddr(host); err != nil && (len(host) > 253 || !hostRE.MatchString(host)) {
		return fmt.Errorf("endpoint host %q is not a hostname or IP", host)
	}
	if c.MTU != 0 && (c.MTU < 1280 || c.MTU > 9000) {
		return fmt.Errorf("mtu must be 0 or 1280-9000")
	}
	if c.PersistentKeepalive < 0 || c.PersistentKeepalive > 65535 {
		return fmt.Errorf("persistent_keepalive must be 0-65535")
	}
	if !c.FullTunnel {
		return c.overlayOnly()
	}
	return nil
}
