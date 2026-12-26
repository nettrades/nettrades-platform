package updater

// signingPublicKey is the public half of the Ed25519 key that signs releases
// of the Coordinator, in PEM form. The private half is kept by a maintainer
// outside the build system (scripts/make-update-signing-key.sh makes the
// pair).
//
// While this is empty no release can be checked, so none is installed.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
var signingPublicKey = ""
