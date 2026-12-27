// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

package wgconf

import (
	"strings"
	"testing"
)

const (
	keyA = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAE="
	keyB = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAI="
)

const usual = `
# From the administrator
[Interface]
Address = 10.10.10.7/24
PrivateKey = ` + keyA + `   # this computer
MTU=1380

[Peer]
publickey = ` + keyB + `
Endpoint = coordinator.example:51821
AllowedIPs = 10.10.10.0/24
AllowedIPs = 10.20.0.0/16, fd00::/64
PersistentKeepalive = 25
`

func TestParseReadsAUsualFile(t *testing.T) {
	c, err := Parse(strings.ReplaceAll(usual, "\n", "\r\n"))
	if err != nil {
		t.Fatal(err)
	}
	want := Config{
		PrivateKey: keyA, Address: "10.10.10.7/24", MTU: 1380, PeerPublicKey: keyB,
		Endpoint: "coordinator.example:51821", AllowedIPs: "10.10.10.0/24, 10.20.0.0/16, fd00::/64", PersistentKeepalive: 25,
	}
	if c != want {
		t.Fatalf("got %+v", c)
	}
	if err := c.Validate(); err != nil {
		t.Fatal(err)
	}
}

func TestParseTakesAFileWithoutAPrivateKey(t *testing.T) {
	c, err := Parse(strings.Replace(usual, "PrivateKey", "# PrivateKey", 1))
	if err != nil || c.PrivateKey != "" || c.Address == "" {
		t.Fatalf("%+v %v", c, err)
	}
}

func TestParseRefusesWhatIsNotTheConnection(t *testing.T) {
	for name, line := range map[string]string{
		"PostUp": "PostUp = touch /tmp/x", "PreDown": "PreDown = true", "Table": "Table = off",
		"SaveConfig": "SaveConfig = true", "FwMark": "FwMark = 1",
	} {
		_, err := Parse(strings.Replace(usual, "MTU=1380", line, 1))
		if err == nil || !strings.Contains(err.Error(), name) {
			t.Errorf("%s: %v", name, err)
		}
	}
}

func TestParseRefusesAFileThatIsNotOneTunnel(t *testing.T) {
	for name, text := range map[string]string{
		"empty":           "",
		"no peer":         "[Interface]\nAddress = 10.0.0.2/32\n",
		"two peers":       usual + "[Peer]\nPublicKey = " + keyA + "\n",
		"two keys":        strings.Replace(usual, "MTU=1380", "PrivateKey = "+keyB, 1),
		"unknown section": usual + "[Other]\n",
		"before one":      "Address = 10.0.0.2/32\n" + usual,
		"bad number":      strings.Replace(usual, "1380", "big", 1),
		"too long":        usual + strings.Repeat("#", maxFile),
	} {
		if _, err := Parse(text); err == nil {
			t.Errorf("%s was accepted", name)
		}
	}
}

// A message goes to a log, so it must not repeat a line that could be a key.
func TestParseDoesNotRepeatAKey(t *testing.T) {
	_, err := Parse(strings.Replace(usual, "PrivateKey = "+keyA, "PrivateKey "+strings.TrimRight(keyA, "="), 1))
	if err == nil || strings.Contains(err.Error(), keyA[:20]) {
		t.Fatal(err)
	}
}
