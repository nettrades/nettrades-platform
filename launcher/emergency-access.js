// =============================================================================
// FILE: launcher/emergency-access.js
// PURPOSE:
//   Builds the psql input for the Launcher's break-glass emergency users
//   (create / revoke). Kept free of Electron so it can be unit-tested.
//
//   psql expands :'var' only in SQL it reads from stdin or a file, never in
//   `psql -c`, so the SQL goes to psql on stdin. Values are set with \set in
//   that same input rather than with `-v`, so the password never appears in
//   a process argument list. Every value is checked against SAFE_VALUE
//   first, so it cannot close the \set quotes.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const crypto = require('node:crypto');

const LOGIN_RE = /^[a-z][a-z0-9_.-]{0,31}$/;
const SAFE_VALUE = /^[A-Za-z0-9 :._-]*$/;
const PASSWORD_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';
const MIN_HOURS = 1;
const MAX_HOURS = 72;
const DEFAULT_HOURS = 4;

function validateLogin(login) {
    return typeof login === 'string' && LOGIN_RE.test(login);
}

// Cryptographically random password (crypto.randomInt, not Math.random).
function generatePassword(length = 24) {
    let out = '';
    for (let i = 0; i < length; i++) {
        out += PASSWORD_CHARS[crypto.randomInt(PASSWORD_CHARS.length)];
    }
    return out;
}

// Hours of validity, clamped to [MIN_HOURS, MAX_HOURS]; DEFAULT_HOURS if not a number.
function clampHours(duration) {
    const h = parseInt(duration, 10);
    if (!Number.isFinite(h)) return DEFAULT_HOURS;
    return Math.min(MAX_HOURS, Math.max(MIN_HOURS, h));
}

function psqlScript(vars, sql) {
    const lines = ['\\set ON_ERROR_STOP on'];
    for (const [name, value] of Object.entries(vars)) {
        if (!/^[a-z_]+$/.test(name) || typeof value !== 'string' || !SAFE_VALUE.test(value)) {
            throw new Error(`unsafe psql variable: ${name}`);
        }
        lines.push(`\\set ${name} '${value}'`);
    }
    lines.push(sql);
    return lines.join('\n') + '\n';
}

function revokeScript(login) {
    if (!validateLogin(login)) throw new Error(`Invalid login: ${login}`);
    return psqlScript({ login }, "DELETE FROM nettrades_emergency_users WHERE login = :'login';");
}

function createScript(password, validUntil) {
    return psqlScript({ pw: password, valid: validUntil }, [
        'INSERT INTO nettrades_emergency_users (login, password_hash, valid_until)',
        "VALUES ('emergency', crypt(:'pw', gen_salt('bf')), :'valid')",
        'ON CONFLICT (login) DO UPDATE SET',
        "  password_hash = crypt(:'pw', gen_salt('bf')),",
        "  valid_until = :'valid';",
    ].join('\n'));
}

module.exports = {
    validateLogin, generatePassword, clampHours, revokeScript, createScript,
    MIN_HOURS, MAX_HOURS, DEFAULT_HOURS,
};
