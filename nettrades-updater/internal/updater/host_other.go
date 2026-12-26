//go:build !unix

package updater

import "errors"

// The Coordinator runs on Linux (on Windows inside WSL, which is Linux), so
// here the package only has to compile.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
var errSystem = errors.New("the Coordinator's updater runs on Linux")

func checkAccount(string) error { return errSystem }

func lock(string) (func(), error) { return nil, errSystem }

func freeBytes(string) (int64, error) { return 0, errSystem }
