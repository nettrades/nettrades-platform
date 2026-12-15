package main

// =============================================================================
// FILE: nettrades-netsvc/token_acl.go
// PURPOSE:
//   Security descriptors for the Windows service token directory, kept in a
//   platform-neutral file so the exact strings are unit-tested on every CI
//   host. Applied by token_acl_windows.go.
//
//   SDDL legend: O:BA owner Administrators; D:P protected DACL (no
//   inheritance from C:\ProgramData, which lets every user create files);
//   OICI inherited by files and subfolders; FA full; FR generic read;
//   0x1200a9 read+execute (traverse); SY SYSTEM; BA Administrators;
//   BU Users.
// =============================================================================

import (
	"fmt"
	"regexp"
	"strings"
)

var sidRE = regexp.MustCompile(`^S-1-[0-9]+(-[0-9]+){1,14}$`)

// nodeDirSDDL is C:\ProgramData\NETTRADES\node (holds the token): SYSTEM and
// Administrators full, optionally one user read-only, nobody else.
func nodeDirSDDL(userSID string) (string, error) {
	s := "O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"
	if userSID != "" {
		if !sidRE.MatchString(userSID) {
			return "", fmt.Errorf("not a SID: %q", userSID)
		}
		s += "(A;OICI;FR;;;" + userSID + ")"
	}
	return s, nil
}

// parentDirSDDL is C:\ProgramData\NETTRADES: owned by Administrators so no
// ordinary user can delete and replace the node directory; Users may only
// traverse and read (the WireGuard subdirectory sets its own stricter ACL).
const parentDirSDDL = "O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)"

// daclTooOpen reports whether an SDDL string grants anything to the broad
// principals that must never see the token.
func daclTooOpen(sddl string) bool {
	d := sddl
	if i := strings.Index(sddl, "D:"); i >= 0 {
		d = sddl[i:]
		if j := strings.Index(d, "S:"); j >= 0 {
			d = d[:j]
		}
	}
	for _, p := range []string{";;;BU)", ";;;WD)", ";;;AU)", ";;;IU)", ";;;AN)", ";;;BG)"} {
		if strings.Contains(d, p) {
			return true
		}
	}
	return false
}
