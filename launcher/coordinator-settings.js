// =============================================================================
// FILE: launcher/coordinator-settings.js
// PURPOSE:
//   Read the Coordinator settings the Launcher needs from the parsed .env
//   (main.js _readEnvFile), refusing anything not really configured
//   (issue #166).
//
//   Before this, a missing ODOO_ADMIN_PASSWORD made the Launcher try the
//   password 'admin', and a missing PROXY_API_KEY sent an empty key. Now a
//   missing, empty or placeholder value stops the call with an error that
//   names the setting, so the operator sees what to fix.
//
//   Interim: ADR-034 replaces these shared Coordinator credentials with the
//   user's own sign-in (OAuth for native apps, RFC 8252). Until then, these
//   values are read in the main process only and never sent to the page.
//
//   Kept free of Electron, like window-guard.js, so it can be unit-tested.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

// Values that are documented defaults or examples, never real secrets.
// Compared case-insensitively, after trimming.
const PLACEHOLDERS = Object.freeze(['admin', 'changeit', 'changeme', 'password']);

// Where the operator sets these; named in every error message.
const ENV_HINT = 'the .env file of the Coordinator install';

// The value of `name` in `env`. Throws when it is missing, empty or a
// placeholder: callers must not continue with a guessed value.
function requiredSetting(env, name) {
    const raw = env ? env[name] : undefined;
    const value = typeof raw === 'string' ? raw.trim() : '';
    if (!value) {
        throw new Error(`${name} is not set in ${ENV_HINT}`);
    }
    if (PLACEHOLDERS.includes(value.toLowerCase())) {
        throw new Error(`${name} is a placeholder ('${value}'); set a real value in ${ENV_HINT}`);
    }
    return raw;
}

module.exports = { PLACEHOLDERS, requiredSetting };
