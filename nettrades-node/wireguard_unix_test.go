//go:build linux || darwin

// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

package main

import (
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/api"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgconf"
)

// These tests are for every system that has the command. Each has its own
// wireguardPlaces (wireguard_linux_test.go, wireguard_darwin_test.go).

func wireguardText(t *testing.T, private string) string {
	t.Helper()
	k, err := wgtypes.GeneratePrivateKey()
	if err != nil {
		t.Fatal(err)
	}
	if private != "" {
		private = "PrivateKey = " + private + "\n"
	}
	return "[Interface]\nAddress = 10.10.10.7/32\n" + private + "[Peer]\nPublicKey = " + k.PublicKey().String() +
		"\nEndpoint = coordinator.example:51821\nAllowedIPs = 10.10.10.0/24\n"
}

func wg(t *testing.T, in string, args ...string) (int, string) {
	t.Helper()
	var out bytes.Buffer
	code := wireguardCmd(args, strings.NewReader(in), &out)
	return code, out.String()
}

func TestTheKeyIsMadeOnceAndOnlyItsPublicHalfIsShown(t *testing.T) {
	wireguardPlaces(t, true)
	code, first := wg(t, "", "key")
	b, err := os.ReadFile(wireguardFile(wireguardKeyFile))
	if code != 0 || err != nil {
		t.Fatal(code, err)
	}
	private, err := wgtypes.ParseKey(strings.TrimSpace(string(b)))
	if err != nil || strings.TrimSpace(first) != private.PublicKey().String() {
		t.Fatalf("shown: %q", first)
	}
	if _, again := wg(t, "", "key"); again != first {
		t.Error("another key the second time")
	}
	for path, want := range map[string]os.FileMode{wireguardDir: 0o700, wireguardFile(wireguardKeyFile): 0o600} {
		if i, err := os.Stat(path); err != nil || i.Mode().Perm() != want {
			t.Errorf("%s: %v %v", path, i.Mode(), err)
		}
	}
	// A damaged key isn't replaced in silence: the administrator knows it.
	if err := os.WriteFile(wireguardFile(wireguardKeyFile), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	if code, _ := wg(t, "", "key"); code != 1 {
		t.Error("a damaged key was accepted")
	}
}

func TestAConfigurationIsCheckedBeforeAnythingChanges(t *testing.T) {
	calls := wireguardPlaces(t, true)
	good := wireguardText(t, "")
	open := filepath.Join(t.TempDir(), "open.conf")
	if err := os.WriteFile(open, []byte(good), 0o644); err != nil {
		t.Fatal(err)
	}
	for name, c := range map[string][]string{
		"a command":       {strings.Replace(good, "[Peer]", "PostUp = true\n[Peer]", 1), "install", "--config-file", "-"},
		"all traffic":     {strings.Replace(good, "10.10.10.0/24", "0.0.0.0/0", 1), "install", "--config-file", "-"},
		"others can read": {"", "install", "--config-file", open},
		"no file":         {"", "install"},
		"not there":       {"", "install", "--config-file", open + "x"},
	} {
		if code, _ := wg(t, c[0], c[1:]...); code != 1 {
			t.Errorf("%s: %d", name, code)
		}
	}
	if code, _ := wg(t, good, "check", "--config-file", "-"); code != 0 {
		t.Error("check refuses a good one")
	}
	if _, err := os.Stat(wireguardDir); !errors.Is(err, os.ErrNotExist) || len(*calls) != 0 {
		t.Errorf("something changed: %v %q", err, *calls)
	}
}

func TestWithoutRootOnlyTheStatusWorks(t *testing.T) {
	calls := wireguardPlaces(t, false)
	for _, what := range []string{"key", "start", "stop", "uninstall", "run"} {
		if code, _ := wg(t, "", what); code != 1 {
			t.Errorf("%s: %d", what, code)
		}
	}
	if code, out := wg(t, "", "status"); code != 0 || !strings.Contains(out, "no tunnel") {
		t.Errorf("%d %s", code, out)
	}
	b := wgBackend{t.Logf}
	for _, err := range []error{b.Install(wgconf.Config{}), b.Start(), b.Stop(), b.Uninstall()} {
		if !errors.Is(err, api.ErrNeedsAdministrator) || !strings.Contains(err.Error(), "sudo ") {
			t.Error(err)
		}
	}
	if len(*calls) != 0 {
		t.Errorf("%q", *calls)
	}
	if code, _ := wg(t, "", "explode"); code == 0 {
		t.Error("an unknown word was accepted")
	}
}
