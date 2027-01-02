// =============================================================================
// FILE: nettrades-node/card_used.go
// PURPOSE:
//
//	Says when models run on the processor although this computer has a graphics
//	card (#934). The engine falls back to the processor by itself: answers come,
//	many times slower, and nothing else would show why.
//
//	What the computer has is read from the card maker's own tools
//	(internal/gpu). What the engine can use, the engine says itself
//	(engine.Cards). They differ where a driver has one part and not the other,
//	as in WSL, which has NVIDIA's tools and no Vulkan for the card.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package main

import (
	"fmt"

	"github.com/nettrades/nettrades-platform/nettrades-node/internal/gpu"
)

// cardNotUsed is a sentence for the person, or "" when there is nothing to say.
// wanted: the engine was started to use graphics cards at all.
func cardNotUsed(cards []gpu.Info, usable []string, wanted bool, goos, goarch string, wsl bool) string {
	// The engine for these has no part for graphics cards (docs/developer/
	// node-architecture.md, Supported platforms): no driver would change that.
	if !wanted || len(usable) > 0 || (goos == "linux" && goarch == "arm64") {
		return ""
	}
	name := ""
	for _, c := range cards {
		// One in the processor that shares the memory is hardly quicker than the
		// processor itself. Apple's are the exception.
		if c.Vendor == "apple" || (!c.Unified && c.VRAMTotalMiB > 0) {
			name = c.Name
			break
		}
	}
	if name == "" {
		return ""
	}
	todo := "Install the newest driver from the maker of the card, and restart the computer."
	switch {
	case wsl:
		todo = "This is Linux inside Windows (WSL), where the card can't be used for this. Install the NETTRADES Launcher in Windows itself."
	case goos == "linux":
		todo = "Install the newest driver from the maker of the card, with its part for Vulkan, and restart the computer."
	case goos == "darwin":
		todo = "Restart the computer. If it stays so, install NETTRADES again."
	}
	return fmt.Sprintf("Models run on the processor, which is much slower, because the %s can't be used. %s", name, todo)
}
