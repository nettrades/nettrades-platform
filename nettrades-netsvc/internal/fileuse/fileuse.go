// =============================================================================
// FILE: nettrades-netsvc/internal/fileuse/fileuse.go
// PURPOSE:
//   Renaming, replacing and deleting files that another program may have
//   open. On Windows this fails while a virus scanner or an indexer looks at
//   a new file, usually for some milliseconds, so the operation is repeated
//   for a short time before its error counts. Elsewhere an open file can be
//   renamed and deleted, and nothing is repeated.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package fileuse

import "time"

// Patience is how long Retry keeps trying.
const Patience = 2 * time.Second

// Retry runs op until it succeeds, fails for another reason than a file that
// is in use, or Patience is over. It returns op's last error.
func Retry(op func() error) error {
	for began, wait := time.Now(), 10*time.Millisecond; ; wait = min(2*wait, 250*time.Millisecond) {
		err := op()
		if err == nil || !InUse(err) || time.Since(began) > Patience {
			return err
		}
		time.Sleep(wait)
	}
}
