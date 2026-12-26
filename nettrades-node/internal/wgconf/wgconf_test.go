package wgconf

import (
	"strings"
	"testing"
)

const k = "YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWE=" // 32 bytes, base64

func good() Config {
	return Config{PrivateKey: k, PeerPublicKey: k, Address: "10.8.0.2/32", AllowedIPs: "10.8.0.0/24, fd00::/64",
		Endpoint: "vpn.example.com:51820", DNS: "10.8.0.1", PersistentKeepalive: 25}
}

func TestValidConfig(t *testing.T) {
	if err := good().Validate(); err != nil {
		t.Fatal(err)
	}
	c := good()
	c.Endpoint = "[2001:db8::1]:51820"
	if err := c.Validate(); err != nil {
		t.Errorf("ipv6 endpoint: %v", err)
	}
}

func TestInjectionAndBadValuesRefused(t *testing.T) {
	cases := map[string]func(*Config){
		"newline in address":  func(c *Config) { c.Address = "10.8.0.2/32\nPostUp = calc.exe" },
		"newline in endpoint": func(c *Config) { c.Endpoint = "h:1\nPostUp = x" },
		"newline in dns":      func(c *Config) { c.DNS = "1.1.1.1\nPostUp=x" },
		"newline in allowed":  func(c *Config) { c.AllowedIPs = "0.0.0.0/0\nTable = off" },
		"short key":           func(c *Config) { c.PrivateKey = "abc" },
		"key with newline":    func(c *Config) { c.PeerPublicKey = k + "\nPostUp=x" },
		"bad psk":             func(c *Config) { c.PresharedKey = "nope" },
		"missing address":     func(c *Config) { c.Address = "" },
		"bad endpoint port":   func(c *Config) { c.Endpoint = "h:99999" },
		"endpoint no port":    func(c *Config) { c.Endpoint = "h" },
		"endpoint bad host":   func(c *Config) { c.Endpoint = "a b:1" },
		"mtu too small":       func(c *Config) { c.MTU = 100 },
		"keepalive negative":  func(c *Config) { c.PersistentKeepalive = -1 },
		"dns not an ip":       func(c *Config) { c.DNS = "dns.google" },
	}
	for name, mut := range cases {
		c := good()
		mut(&c)
		if err := c.Validate(); err == nil {
			t.Errorf("%s: must be refused", name)
		} else if strings.Contains(err.Error(), "\n") {
			t.Errorf("%s: error must not echo raw newlines: %q", name, err)
		}
	}
}

// Without FullTunnel the tunnel may only route the Coordinator's private
// overlay network, and DNS must be a server on that network.
func TestOverlayOnlyByDefault(t *testing.T) {
	refused := map[string]func(*Config){
		"ipv4 default route":         func(c *Config) { c.AllowedIPs = "0.0.0.0/0" },
		"ipv6 default route":         func(c *Config) { c.AllowedIPs = "10.8.0.0/24, ::/0" },
		"split default 0/1 + 128/1":  func(c *Config) { c.AllowedIPs = "0.0.0.0/1, 128.0.0.0/1" },
		"public ipv4 range":          func(c *Config) { c.AllowedIPs = "10.8.0.0/24, 8.8.8.0/24" },
		"public ipv6 range":          func(c *Config) { c.AllowedIPs = "2001:db8::/32" },
		"dns outside overlay":        func(c *Config) { c.DNS = "1.1.1.1" },
		"second dns outside":         func(c *Config) { c.DNS = "10.8.0.1, 9.9.9.9" },
		"dns private but not routed": func(c *Config) { c.DNS = "192.168.1.1" },
	}
	for name, mut := range refused {
		c := good()
		mut(&c)
		if err := c.Validate(); err == nil {
			t.Errorf("%s: must be refused without full_tunnel", name)
		}
	}

	accepted := map[string]func(*Config){
		"coordinator overlay":  func(c *Config) {},
		"wide private range":   func(c *Config) { c.AllowedIPs = "10.0.0.0/8"; c.DNS = "" },
		"cgnat overlay":        func(c *Config) { c.AllowedIPs = "100.64.0.0/24"; c.DNS = "100.64.0.1" },
		"ula overlay with dns": func(c *Config) { c.AllowedIPs = "fd00::/64"; c.DNS = "fd00::1" },
		"172.16/12 overlay":    func(c *Config) { c.AllowedIPs = "172.20.0.0/16"; c.DNS = "172.20.0.53" },
	}
	for name, mut := range accepted {
		c := good()
		mut(&c)
		if err := c.Validate(); err != nil {
			t.Errorf("%s: must be accepted: %v", name, err)
		}
	}
}

// FullTunnel is the explicit opt-in for routing all traffic through the
// tunnel; with it, default routes and any DNS server are accepted.
func TestFullTunnelOptIn(t *testing.T) {
	c := good()
	c.FullTunnel = true
	c.AllowedIPs = "0.0.0.0/0, ::/0"
	c.DNS = "1.1.1.1"
	if err := c.Validate(); err != nil {
		t.Fatalf("full tunnel with opt-in must be accepted: %v", err)
	}
	// The opt-in does not relax the other checks.
	c.AllowedIPs = "0.0.0.0/0\nTable = off"
	if err := c.Validate(); err == nil {
		t.Error("injection must still be refused with full_tunnel")
	}
}
