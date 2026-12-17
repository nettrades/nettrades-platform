//go:build windows

// =============================================================================
// FILE: nettrades-netsvc/internal/selling/owner_windows.go
// PURPOSE:
//   fileOwner on Windows. A Windows computer is never sold, because gVisor
//   doesn't run on Windows, and Collect reads no files there. So the owner
//   is always "can't be read", and nothing could be trusted even if it were
//   asked.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package selling

import "os"

func fileOwner(os.FileInfo) (uint32, bool) { return 0, false }
