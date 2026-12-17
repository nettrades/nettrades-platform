// =============================================================================
// FILE: launcher/update-signing-key.js
// PURPOSE:
//   The public half of the Ed25519 key that signs Linux update metadata
//   (issue #193, update-signature.js). The private half is kept by a
//   maintainer, outside the build system, and never goes into CI.
//
//   Make the key pair once with scripts/make-update-signing-key.sh, paste the
//   public key printed by it below, and keep the private key offline.
//
//   While this is empty, Linux automatic updates stay off (updater.js
//   updateSupport): an update that cannot be checked is not installed.
//   Windows and macOS are not affected; they rely on code signing.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// =============================================================================
'use strict';

const UPDATE_SIGNING_PUBLIC_KEY = '';

module.exports = { UPDATE_SIGNING_PUBLIC_KEY };
