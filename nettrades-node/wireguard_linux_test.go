// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

package main

import (
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/api"
	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgconf"
)

// wireguardPlaces gives the command folders of its own, and a systemctl that
// only records what it is asked.
func wireguardPlaces(t *testing.T, root bool) *[]string {
	t.Helper()
	calls := fakeSystem(t, root, nil)
	saved := []string{wireguardDir, wireguardProgramDir, wireguardUnitPath, wireguardStatusFile}
	t.Cleanup(func() {
		wireguardDir, wireguardProgramDir, wireguardUnitPath, wireguardStatusFile = saved[0], saved[1], saved[2], saved[3]
	})
	dir := t.TempDir()
	wireguardDir, wireguardProgramDir = filepath.Join(dir, "etc"), filepath.Join(dir, "opt")
	wireguardUnitPath, wireguardStatusFile = filepath.Join(dir, wireguardUnit), filepath.Join(dir, "status.json")
	return calls
}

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

func TestInstallWritesTheServiceAndStartsIt(t *testing.T) {
	calls := wireguardPlaces(t, true)
	_, public := wg(t, "", "key")
	if code, _ := wg(t, wireguardText(t, ""), "install", "--config-file", "-"); code != 0 {
		t.Fatal(code)
	}
	if want := []string{"systemctl daemon-reload", "systemctl enable " + wireguardUnit, "systemctl restart " + wireguardUnit}; !slices.Equal(*calls, want) {
		t.Errorf("%q", *calls)
	}
	program := filepath.Join(wireguardProgramDir, "nettrades-node")
	unit, _ := os.ReadFile(wireguardUnitPath)
	for _, line := range []string{"ExecStart=" + program + " wireguard run", "CapabilityBoundingSet=CAP_NET_ADMIN", "ProtectSystem=strict"} {
		if !strings.Contains(string(unit), line+"\n") {
			t.Errorf("the unit has no %q", line)
		}
	}
	if i, err := os.Stat(program); err != nil || i.Mode().Perm() != 0o755 {
		t.Error("the program:", err)
	}
	if _, again := wg(t, "", "key"); again != public {
		t.Error("the installation changed the key the administrator knows")
	}

	// A key the administrator made takes its place, in the one file for it.
	mine, _ := wgtypes.GeneratePrivateKey()
	if code, _ := wg(t, wireguardText(t, mine.String()), "install", "--config-file", "-"); code != 0 {
		t.Fatal(code)
	}
	if _, now := wg(t, "", "key"); strings.TrimSpace(now) != mine.PublicKey().String() {
		t.Error("the key of the configuration isn't used")
	}
	if b, _ := os.ReadFile(wireguardFile(wireguardConfFile)); len(b) == 0 || strings.Contains(string(b), mine.String()) {
		t.Error("the configuration holds the private key, or is empty")
	}

	*calls = nil
	if code, _ := wg(t, "", "uninstall"); code != 0 || indexOf(*calls, "systemctl disable --now "+wireguardUnit) != 0 {
		t.Errorf("%d %q", code, *calls)
	}
	for _, path := range []string{wireguardDir, wireguardProgramDir, wireguardUnitPath} {
		if _, err := os.Stat(path); !errors.Is(err, os.ErrNotExist) {
			t.Error("still there:", path)
		}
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
