'use strict';
// What a person enters to make this computer a GPU worker (#189, #322,
// ADR-047): the Coordinator's address and its join token. The Deploy tab
// checks them here (deploy-control.js). The token never becomes a word of a
// command, so it does not appear in the process list or in a log.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.

// A host name or IPv4 address, or https://HOST[:PORT]; the installer adds
// port 8443 (the Coordinator's NODE listener) when none is given.
const COORDINATOR_RE = /^(https:\/\/)?[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(:[0-9]{1,5})?$/;
// nte2.<enrolment token>.<the NODE authority's certificate, base64url>.
const JOIN_TOKEN_RE = /^nte2\.[A-Za-z0-9_-]{20,128}\.[A-Za-z0-9_-]{100,8192}$/;

// Returns an error message, or null when the options are valid. Messages
// never repeat the token.
function validateWorkerInstall(options) {
    const { coordinator, token } = options || {};
    if (!coordinator || !token) return 'The Coordinator address and the enrolment token are required.';
    if (typeof coordinator !== 'string' || !COORDINATOR_RE.test(coordinator)) {
        return `Invalid Coordinator address: ${String(coordinator).slice(0, 80)} (a host name or IP address, or https://HOST:PORT)`;
    }
    if (typeof token !== 'string' || !JOIN_TOKEN_RE.test(token)) {
        return 'Invalid enrolment token: paste the whole token (it starts with nte2.)';
    }
    return null;
}

module.exports = { validateWorkerInstall };
