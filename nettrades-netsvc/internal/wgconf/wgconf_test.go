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
