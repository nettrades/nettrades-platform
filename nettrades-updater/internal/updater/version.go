package updater

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"
)

// Version is a release version: 1.4.0, or 1.4.0-rc.1 for one that is still
// being tried out.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
type Version struct {
	core [3]int
	pre  []string
}

var versionRE = regexp.MustCompile(`^(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$`)

// ParseVersion reads a release version. The pattern also makes a version
// safe to use as the name of a folder.
func ParseVersion(s string) (Version, error) {
	m := versionRE.FindStringSubmatch(s)
	if m == nil || len(s) > 64 {
		return Version{}, fmt.Errorf("not a release version: %q", shorten(s, 40))
	}
	var v Version
	for i := range v.core {
		v.core[i], _ = strconv.Atoi(m[i+1])
	}
	if m[4] != "" {
		v.pre = strings.Split(m[4], ".")
	}
	return v, nil
}

// Early reports whether this is a version for the early channel only.
func (v Version) Early() bool { return len(v.pre) > 0 }

// Major is the first number. When it changes, something may work differently.
func (v Version) Major() int { return v.core[0] }

// Compare returns -1, 0 or 1 in the order of semver.org: 1.4.0-rc.1 comes
// before 1.4.0.
func (v Version) Compare(w Version) int {
	for i := range v.core {
		if c := compareInts(v.core[i], w.core[i]); c != 0 {
			return c
		}
	}
	switch {
	case len(v.pre) == 0 && len(w.pre) == 0:
		return 0
	case len(v.pre) == 0:
		return 1
	case len(w.pre) == 0:
		return -1
	}
	for i := 0; i < len(v.pre) && i < len(w.pre); i++ {
		if c := compareParts(v.pre[i], w.pre[i]); c != 0 {
			return c
		}
	}
	return compareInts(len(v.pre), len(w.pre))
}

func compareParts(a, b string) int {
	x, errA := strconv.Atoi(a)
	y, errB := strconv.Atoi(b)
	switch {
	case errA == nil && errB == nil:
		return compareInts(x, y)
	case errA == nil:
		return -1 // numbers come before words
	case errB == nil:
		return 1
	}
	return strings.Compare(a, b)
}

func compareInts(a, b int) int {
	switch {
	case a < b:
		return -1
	case a > b:
		return 1
	}
	return 0
}

func shorten(s string, n int) string {
	if len(s) > n {
		return s[:n] + "..."
	}
	return s
}
