// =============================================================================
// FILE: nettrades-netsvc/parentwatch_windows.go
// PURPOSE:
//   survivePipeClose for Windows. See parentwatch.go.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package main

// survivePipeClose does nothing on Windows: there is no SIGPIPE, and a write
// to a closed pipe already returns an error.
func survivePipeClose() {}
