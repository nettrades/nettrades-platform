'use strict';
// Arguments for scripts/install-spoke.sh, the GPU worker installer (#189,
// #322, ADR-047).
//
// The Coordinator's join token (from configure-hub-for-spokes.sh on the
// Coordinator) is written to the installer's standard input and the
// installer is told to read it from there (--token-file=-). It is never a
// command-line argument, so it does not appear in the process list, and the
// arguments can be logged as they are.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

// A host name or IPv4 address, or https://HOST[:PORT]; the installer adds
// port 8443 (the Coordinator's NODE listener) when none is given.
const COORDINATOR_RE = /^(https:\/\/)?[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(:[0-9]{1,5})?$/;
// nte2.<enrolment token>.<the NODE authority's certificate, base64url>.
const JOIN_TOKEN_RE = /^nte2\.[A-Za-z0-9_-]{20,128}\.[A-Za-z0-9_-]{100,8192}$/;

// Returns an error message, or null when the options are valid. Messages
// never repeat the token.
function validateSpokeInstall(options) {
    const { coordinator, token, nodeName } = options || {};
    if (!coordinator || !token) return 'The Coordinator address and the enrolment token are required.';
    if (typeof coordinator !== 'string' || !COORDINATOR_RE.test(coordinator)) {
        return `Invalid Coordinator address: ${String(coordinator).slice(0, 80)} (a host name or IP address, or https://HOST:PORT)`;
    }
    if (typeof token !== 'string' || !JOIN_TOKEN_RE.test(token)) {
        return 'Invalid enrolment token: paste the whole token from configure-hub-for-spokes.sh (it starts with nte2.)';
    }
    if (nodeName && !/^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$/.test(nodeName)) return `Invalid node name: ${nodeName}`;
    return null;
}

// Returns { args, stdin }: the arguments for `bash`, which hold no secret,
// and the text to write to the installer's standard input.
function spokeInstallArgs(scriptPath, options) {
    const { coordinator, token, nodeName } = options;
    const args = [scriptPath, `--coordinator=${coordinator}`, '--token-file=-'];
    if (nodeName) args.push(`--node-name=${nodeName}`);
    return { args, stdin: `${token}\n` };
}

module.exports = { validateSpokeInstall, spokeInstallArgs };
