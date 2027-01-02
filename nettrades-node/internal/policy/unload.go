// =============================================================================
// FILE: nettrades-node/internal/policy/unload.go
// PURPOSE:
//
//	How long a model stays loaded without a request (#173,
//	docs/developer/node-host-safety.md section 10). The person at the computer
//	chooses it. internal/giveback acts on it. And whether the computer stays
//	awake while the NODE works (section 8), which internal/awake acts on, and
//	whether it answers for other people (#611), which internal/answering does.
//	And how hot the graphics card may get (section 7), for internal/giveback,
//	and when nobody is at the computer (section 5.2), for internal/presence.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package policy

import "fmt"

const (
	// DefaultUnloadMinutes counts until somebody chooses.
	DefaultUnloadMinutes = 60
	// A model that is stopped sooner would be loaded again and again.
	MinUnloadMinutes = 5
	MaxUnloadMinutes = 24 * 60
	// The highest temperature of the graphics card in °C. Makers let their
	// cards get a little hotter than 85, so a higher limit would do nothing.
	DefaultTemperature = 85
	MinTemperature     = 60
	MaxTemperature     = 85
	// Minutes without keyboard and mouse until nobody is at the computer. Who
	// reads or is on the phone often touches nothing for some minutes.
	DefaultAwayMinutes = 15
	MinAwayMinutes     = 5
	MaxAwayMinutes     = 120
)

func unloadAfter(local Settings) int {
	if local.UnloadAfterMinutes == nil {
		return DefaultUnloadMinutes
	}
	return *local.UnloadAfterMinutes
}

func stayAwake(local Settings) bool { return local.StayAwake == nil || *local.StayAwake }

func answerOthers(local Settings) bool { return local.AnswerOthers == nil || *local.AnswerOthers }

func checkUnload(minutes *int) error {
	if minutes == nil || *minutes == 0 || (*minutes >= MinUnloadMinutes && *minutes <= MaxUnloadMinutes) {
		return nil
	}
	return fmt.Errorf("unload_after_minutes is 0 (never) or %d to %d", MinUnloadMinutes, MaxUnloadMinutes)
}

func temperatureLimit(local Settings) int {
	if local.TemperatureLimit == nil {
		return DefaultTemperature
	}
	return *local.TemperatureLimit
}

func checkTemperature(degrees *int) error {
	if degrees == nil || (*degrees >= MinTemperature && *degrees <= MaxTemperature) {
		return nil
	}
	return fmt.Errorf("temperature_limit is %d to %d", MinTemperature, MaxTemperature)
}

func awayAfter(local Settings) int {
	if local.AwayAfterMinutes == nil {
		return DefaultAwayMinutes
	}
	return *local.AwayAfterMinutes
}

func checkAway(minutes *int) error {
	if minutes == nil || (*minutes >= MinAwayMinutes && *minutes <= MaxAwayMinutes) {
		return nil
	}
	return fmt.Errorf("away_after_minutes is %d to %d", MinAwayMinutes, MaxAwayMinutes)
}
