// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

package wgtunnel

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"
	"time"
)

func TestTheReportIsReadBack(t *testing.T) {
	file, now := filepath.Join(t.TempDir(), "status.json"), time.Now()
	if err := writeStatus(file, Status{Running: true, State: "running", Connected: true, Address: "10.0.0.2/32", UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	s, err := ReadStatus(file, true, now.Add(10*time.Second))
	if err != nil || !s.Installed || !s.Running || !s.Connected || s.Address != "10.0.0.2/32" {
		t.Fatalf("%+v %v", s, err)
	}
	// Every program on the computer may read it; only its writer changes it.
	if i, _ := os.Stat(file); runtime.GOOS != "windows" && i.Mode().Perm() != 0o644 {
		t.Fatal(i.Mode())
	}
	// A service that was killed leaves its last report behind.
	if s, _ = ReadStatus(file, true, now.Add(time.Minute)); s.Running || s.Connected || s.State != "stopped" {
		t.Fatalf("an old report counts: %+v", s)
	}
}

func TestWithoutAReport(t *testing.T) {
	file := filepath.Join(t.TempDir(), "status.json")
	for installed, state := range map[bool]string{true: "stopped", false: "not_installed"} {
		if s, err := ReadStatus(file, installed, time.Now()); err != nil || s.Running || s.State != state {
			t.Errorf("%+v %v", s, err)
		}
	}
	if err := os.WriteFile(file, []byte("{"), 0o600); err != nil {
		t.Fatal(err)
	}
	if s, err := ReadStatus(file, true, time.Now()); err != nil || s.Running {
		t.Errorf("a damaged report counts: %+v %v", s, err)
	}
}
