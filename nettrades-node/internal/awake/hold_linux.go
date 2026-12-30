// =============================================================================
// FILE: nettrades-node/internal/awake/hold_linux.go
// PURPOSE:
//
//	Linux: an inhibitor of logind for sleep. Not for "idle" as well: some
//	desktops then keep the screen on. The battery is in /sys.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package awake

import (
	"os"
	"path/filepath"
	"strings"
)

func systemHold() (func(), error) {
	return holdWith("systemd-inhibit", "--what=sleep", "--mode=block", "--who=NETTRADES",
		"--why=An answer or a download is on its way", "cat")
}

func systemOnBattery() bool { return onBattery("/sys/class/power_supply") }

// onBattery reads the power supplies under root. One that says "Mains" and is
// online decides. The battery of a mouse or a headset isn't the computer's.
func onBattery(root string) bool {
	supplies, _ := filepath.Glob(filepath.Join(root, "*"))
	discharging := false
	for _, dir := range supplies {
		is := func(file, value string) bool {
			b, err := os.ReadFile(filepath.Join(dir, file))
			return err == nil && strings.TrimSpace(string(b)) == value
		}
		if is("type", "Mains") && is("online", "1") {
			return false
		}
		if is("type", "Battery") && !is("scope", "Device") && is("status", "Discharging") {
			discharging = true
		}
	}
	return discharging
}
