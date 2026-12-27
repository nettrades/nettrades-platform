// =============================================================================
// FILE: nettrades-node/internal/policy/own_models.go
// PURPOSE:
//
//	Which models this computer may run for the person at it (#616).
//
//	On a NODE alone the person decides. On a NODE of an organisation its rule
//	counts: any model, those on its list, or one model only. The rule counts
//	without a connection to the Coordinator too.
//
//	A model is known by the SHA-256 of its file, not by its name: a name can be
//	given to any file.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package policy

import (
	"regexp"
	"strings"
)

// The choices, as the Coordinator names them.
const (
	OwnModelsAny    = "any"
	OwnModelsListed = "listed"
	OwnModelsFixed  = "fixed" // one model only
	// ownModelsUnknown: the organisation's rule can't be read. Nothing runs.
	ownModelsUnknown = "unknown"
)

var modelDigest = regexp.MustCompile(`^[0-9a-f]{64}$`)

// OwnModel is a model of the organisation's list.
type OwnModel struct {
	Name   string `json:"name"` // for people to read
	SHA256 string `json:"sha256"`
}

// OwnModels is the rule.
type OwnModels struct {
	Choice string     `json:"choice"`
	Models []OwnModel `json:"models"`
}

// AnyModel is the rule of a NODE alone, and of an organisation that made none.
func AnyModel() OwnModels { return OwnModels{Choice: OwnModelsAny, Models: []OwnModel{}} }

// KnownOwnModels is r, or a rule that allows nothing when r is nil or has
// something that this version doesn't know.
func KnownOwnModels(r *OwnModels) OwnModels {
	unknown := OwnModels{Choice: ownModelsUnknown, Models: []OwnModel{}}
	if r == nil {
		return unknown
	}
	switch r.Choice {
	case OwnModelsAny:
		return AnyModel()
	case OwnModelsListed, OwnModelsFixed:
	default:
		return unknown
	}
	for _, m := range r.Models {
		if !modelDigest.MatchString(m.SHA256) {
			return unknown
		}
	}
	if r.Choice == OwnModelsFixed && len(r.Models) != 1 {
		return unknown
	}
	return OwnModels{Choice: r.Choice, Models: append([]OwnModel{}, r.Models...)}
}

// Free reports whether every model is allowed, so no file has to be read.
func (o OwnModels) Free() bool { return o.Choice == OwnModelsAny }

// Allows reports whether the file with this SHA-256 may run. "" is a file
// whose SHA-256 isn't known.
func (o OwnModels) Allows(sha256 string) bool {
	if o.Free() {
		return true
	}
	for _, m := range o.Models {
		if sha256 != "" && strings.EqualFold(m.SHA256, sha256) {
			return true
		}
	}
	return false
}

// Refusal says why a model may not run, and what may.
func (o OwnModels) Refusal() string {
	switch {
	case o.Choice == ownModelsUnknown:
		return "your organisation's rule for models on this computer isn't known yet"
	case len(o.Models) == 0:
		return "your organisation allows no models of your own on this computer"
	}
	names := make([]string, 0, namedModels+1)
	for _, m := range o.Models[:min(len(o.Models), namedModels)] {
		names = append(names, m.Name)
	}
	if len(o.Models) > namedModels {
		names = append(names, "...")
	}
	return "your organisation allows only these models on this computer: " + strings.Join(names, ", ")
}

// namedModels is how many models a refusal names.
const namedModels = 10
