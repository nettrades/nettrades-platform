// =============================================================================
// FILE: nettrades-node/internal/wgconf/parse.go
// PURPOSE:
//   Reads a WireGuard configuration file in the usual wg-quick format, as an
//   administrator hands it out, for `nettrades-node wireguard install`.
//
//   Only settings that describe the connection are known. Any other one is
//   refused by its name: above all PostUp and the like, which are commands
//   that would run as root. PrivateKey may be missing: then the NODE uses the
//   key it made itself, which never leaves the computer (ADR-009).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package wgconf

import (
	"fmt"
	"strconv"
	"strings"
)

// maxFile is far more than a configuration with one peer needs.
const maxFile = 1 << 14

// Parse reads a configuration file. Validate checks the values.
func Parse(text string) (Config, error) {
	var c Config
	if len(text) > maxFile {
		return c, fmt.Errorf("the configuration is too long")
	}
	section, peers, interfaces := "", 0, 0
	// More than one Address or AllowedIPs line means all of them together.
	add := func(to *string, v string) {
		if *to != "" {
			v = *to + ", " + v
		}
		*to = v
	}
	seen := map[string]bool{}
	for i, line := range strings.Split(text, "\n") {
		line, _, _ = strings.Cut(line, "#")
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		if strings.HasPrefix(line, "[") {
			section = strings.ToLower(line)
			switch section {
			case "[interface]":
				interfaces++
			case "[peer]":
				peers++
			default:
				return c, fmt.Errorf("line %d: there is no section %s", i+1, line)
			}
			if interfaces > 1 || peers > 1 {
				return c, fmt.Errorf("the configuration must have one [Interface] and one [Peer]: a NODE connects to its Coordinator only")
			}
			continue
		}
		name, value, ok := strings.Cut(line, "=")
		name, value = strings.TrimSpace(name), strings.TrimSpace(value)
		if !ok || value == "" {
			// The line itself is not shown: it may hold a key.
			return c, fmt.Errorf("line %d is not \"Name = value\"", i+1)
		}
		what := section + strings.ToLower(name)
		number := func(to *int) error {
			n, err := strconv.Atoi(value)
			if err != nil {
				return fmt.Errorf("%s must be a number", name)
			}
			*to = n
			return nil
		}
		repeats := what == "[interface]address" || what == "[interface]dns" || what == "[peer]allowedips"
		if seen[what] && !repeats {
			return c, fmt.Errorf("%s is there twice", name)
		}
		seen[what] = true
		var err error
		switch what {
		case "[interface]privatekey":
			c.PrivateKey = value
		case "[interface]address":
			add(&c.Address, value)
		case "[interface]dns":
			add(&c.DNS, value)
		case "[interface]mtu":
			err = number(&c.MTU)
		case "[peer]publickey":
			c.PeerPublicKey = value
		case "[peer]presharedkey":
			c.PresharedKey = value
		case "[peer]endpoint":
			c.Endpoint = value
		case "[peer]allowedips":
			add(&c.AllowedIPs, value)
		case "[peer]persistentkeepalive":
			if !strings.EqualFold(value, "off") {
				err = number(&c.PersistentKeepalive)
			}
		default:
			return c, fmt.Errorf("line %d: %q isn't known here. A configuration may only describe the connection: no commands, no routing tables", i+1, name)
		}
		if err != nil {
			return c, err
		}
	}
	if interfaces == 0 || peers == 0 {
		return c, fmt.Errorf("the configuration needs an [Interface] and a [Peer] section")
	}
	return c, nil
}
