// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

package main

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/wgtunnel"
)

// wireguardPlaces gives the command folders of its own, and a launchctl that
// only records what it is asked. Starting writes the report that the real
// service writes, unless broken is set.
func wireguardPlaces(t *testing.T, root bool) *[]string {
	t.Helper()
	dir := t.TempDir()
	places := []*string{&wireguardDir, &wireguardProgramDir, &wireguardUnitPath, &wireguardStatusFile, &wireguardLog}
	for i, name := range []string{"etc", "opt", "tunnel.plist", "run/status.json", "log/wireguard.log"} {
		old := *places[i]
		t.Cleanup(func() { *places[i] = old })
		*places[i] = filepath.Join(dir, name)
	}
	oldRoot, oldRun := isRoot, launchctl
	t.Cleanup(func() { isRoot, launchctl = oldRoot, oldRun })
	isRoot = func() bool { return root }
	calls, loaded := &[]string{}, false
	launchctl = func(_ context.Context, args ...string) ([]byte, error) {
		if args[0] == "print" {
			if loaded {
				return nil, nil
			}
			return nil, errors.New("could not find the service")
		}
		*calls = append(*calls, strings.Join(args, " "))
		loaded = args[0] == "bootstrap"
		if loaded && !broken {
			if err := wireguardPlace(); err != nil {
				t.Fatal(err)
			}
			b, _ := json.Marshal(wgtunnel.Status{Running: true, UpdatedAt: time.Now()})
			if err := os.WriteFile(wireguardStatusFile, b, 0o644); err != nil {
				t.Fatal(err)
			}
		}
		return nil, nil
	}
	return calls
}

var broken bool

func TestTheLaunchDaemonIsWrittenStartedAndRemoved(t *testing.T) {
	calls := wireguardPlaces(t, true)
	_, public := wg(t, "", "key")
	start, stop := "bootstrap system "+wireguardUnitPath, "bootout "+tunnelService
	for range 2 { // the second time it replaces the one that runs
		if code, _ := wg(t, wireguardText(t, ""), "install", "--config-file", "-"); code != 0 {
			t.Fatal(code)
		}
	}
	if want := []string{start, stop, start}; !slices.Equal(*calls, want) {
		t.Errorf("%q", *calls)
	}
	program := filepath.Join(wireguardProgramDir, "nettrades-node")
	plist, _ := os.ReadFile(wireguardUnitPath)
	if !strings.Contains(string(plist), "<string>"+program+"</string>\n\t\t<string>wireguard</string>\n\t\t<string>run</string>") {
		t.Errorf("the daemon starts something else:\n%s", plist)
	}
	if i, err := os.Stat(program); err != nil || i.Mode().Perm() != 0o755 {
		t.Error("the program:", err)
	}
	if _, again := wg(t, "", "key"); again != public {
		t.Error("the installation changed the key the administrator knows")
	}
	if code, _ := wg(t, "", "uninstall"); code != 0 {
		t.Error("uninstall:", code)
	}
	for _, path := range []string{wireguardDir, wireguardProgramDir, wireguardUnitPath, wireguardLog, filepath.Dir(wireguardStatusFile)} {
		if _, err := os.Stat(path); !errors.Is(err, os.ErrNotExist) {
			t.Error("still there:", path)
		}
	}
}

func TestATunnelThatDoesntStartIsSaid(t *testing.T) {
	wireguardPlaces(t, true)
	old := wireguardReadyIn
	broken, wireguardReadyIn = true, 300*time.Millisecond
	t.Cleanup(func() { broken, wireguardReadyIn = false, old })
	if code, _ := wg(t, wireguardText(t, ""), "install", "--config-file", "-"); code != 1 {
		t.Errorf("it says it is up: %d", code)
	}
}
