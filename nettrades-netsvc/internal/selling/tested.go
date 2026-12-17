// =============================================================================
// FILE: nettrades-netsvc/internal/selling/tested.go
// PURPOSE:
//   The NETTRADES tested list: the NVIDIA GPU families, and the host driver
//   versions for each, that have been tested with the pinned gVisor release
//   (design section 16). For each, the tests show that buyers' work runs in
//   gVisor, and that GPU memory is cleared before the GPU goes back to the
//   organisation: the GPU resets, or the driver clears its memory between
//   processes. A GPU that isn't on the list is never sold.
//
//   The list starts empty, because no family has been tested yet, so no
//   computer with a GPU can be sold. Families are added one at a time, each
//   with its test evidence, in a reviewed change.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package selling

import (
	"strings"
	"unicode"
)

// TestedGPU is one family on the tested list.
type TestedGPU struct {
	// Family is the name shown to the administrator, for example "H100".
	Family string
	// Tokens identify the family in nvidia-smi's GPU name. Every token must
	// appear as a whole word, ignoring case, so "L4" matches "NVIDIA L4" but
	// not "NVIDIA L40S". An entry without tokens matches nothing.
	Tokens []string
	// Drivers are the host driver versions tested with this family, for
	// example "570.172.08".
	Drivers []string
}

// TestedList is the list shipped with this release. It is empty: no family
// has been tested yet.
var TestedList []TestedGPU

// familyOf returns the first family on the list that the GPU name belongs
// to, and false when there is none.
func familyOf(name string, list []TestedGPU) (TestedGPU, bool) {
	words := map[string]bool{}
	for _, w := range strings.FieldsFunc(strings.ToLower(name), func(r rune) bool {
		return !unicode.IsLetter(r) && !unicode.IsDigit(r)
	}) {
		words[w] = true
	}
	for _, fam := range list {
		if len(fam.Tokens) == 0 {
			continue
		}
		all := true
		for _, tok := range fam.Tokens {
			if !words[strings.ToLower(tok)] {
				all = false
				break
			}
		}
		if all {
			return fam, true
		}
	}
	return TestedGPU{}, false
}

// hasDriver reports whether driver version v was tested with this family.
func (t TestedGPU) hasDriver(v version) bool {
	return listed(t.Drivers, v)
}
