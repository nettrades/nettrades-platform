// =============================================================================
// FILE: nettrades-node/internal/awake/hold_darwin.go
// PURPOSE:
//
//	macOS: caffeinate, which comes with it. -i keeps the system awake and not
//	the screen.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package awake

import (
	"os/exec"
	"strings"
)

func systemHold() (func(), error) { return holdWith("/usr/bin/caffeinate", "-i", "/bin/cat") }

func systemOnBattery() bool {
	out, err := exec.Command("/usr/bin/pmset", "-g", "batt").Output()
	return err == nil && strings.Contains(string(out), "'Battery Power'")
}
