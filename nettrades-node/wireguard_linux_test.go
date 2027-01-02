// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

package main

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"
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
