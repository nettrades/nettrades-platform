//go:build !windows

// =============================================================================
// FILE: nettrades-netsvc/internal/selling/owner_unix.go
// PURPOSE:
//   fileOwner on Linux and macOS: the user ID of a file's owner, from the
//   file's stat data. collect.go uses it to check that only root can change
//   runsc.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package selling

import (
	"os"
	"syscall"
)

func fileOwner(fi os.FileInfo) (uint32, bool) {
	st, ok := fi.Sys().(*syscall.Stat_t)
	if !ok {
		return 0, false
	}
	return st.Uid, true
}
