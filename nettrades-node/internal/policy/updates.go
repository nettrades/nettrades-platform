package policy

// UpdateRule is what an organisation says about NETTRADES's own updates on
// its computers (#321, ADR-041). The Launcher follows it: it brings the
// updates, and this program with them.
//
// Without a connection the last rule goes on counting. Before the first
// answer, and when the stored rule can't be read, no update is looked for:
// what the administrator chose isn't known yet.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
type UpdateRule struct {
	// ByThemselves: updates come without anybody doing something. False:
	// none is looked for.
	ByThemselves bool `json:"by_themselves"`
	// WaitDays is how long a version is out before it is taken.
	WaitDays int `json:"wait_days"`
	// Major is the major version of the Coordinator: its computers follow it
	// to a new one, so nobody approves twice. 0 is not known; the person is
	// asked then, as on a computer on its own.
	Major int `json:"major"`
}

// MostWaitDays is the longest that a version can wait (settings.py).
const MostWaitDays = 30

// KnownUpdates is the rule with a time that can be; nil stays nil.
func KnownUpdates(r *UpdateRule) *UpdateRule {
	if r == nil {
		return nil
	}
	return &UpdateRule{ByThemselves: r.ByThemselves, WaitDays: min(max(r.WaitDays, 0), MostWaitDays), Major: max(r.Major, 0)}
}
