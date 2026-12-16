// =============================================================================
// FILE: launcher/ipc-validate.js
// PURPOSE:
//   Checks for arguments that IPC handlers in main.js act on. The renderer is
//   not trusted with the file system, the .env file or where secrets are
//   sent: a script that gets into the page must not be able to delete files
//   outside the models folder, add lines to .env, or point the Launcher's API
//   keys at a server it chose (ADR-022, ADR-025). Kept free of Electron so it
//   can be unit-tested.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const fs = require('fs');
const path = require('path');

// The real path of `target` if it is strictly inside `parent` (never the
// parent itself), after symlinks are resolved on both sides; otherwise null.
function realPathInside(target, parent) {
    if (typeof target !== 'string' || !target || typeof parent !== 'string' || !parent) return null;
    let realTarget;
    let realParent;
    try {
        realTarget = fs.realpathSync(target);
        realParent = fs.realpathSync(parent);
    } catch {
        return null;
    }
    const rel = path.relative(realParent, realTarget);
    if (!rel || rel === '..' || rel.startsWith(`..${path.sep}`) || path.isAbsolute(rel)) return null;
    return realTarget;
}

// A model file or folder name: letters, digits, '.', '_' and '-', not
// starting with '.', at most 200 characters.
function isSafeModelName(name) {
    return typeof name === 'string' && /^[A-Za-z0-9_-][A-Za-z0-9._-]{0,199}$/.test(name);
}

// A secret's key as the Odoo secrets API names it. Must not start with '.'
// so that '.' and '..' cannot walk the URL path.
function isSafeCredentialKey(key) {
    return typeof key === 'string' && /^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}$/.test(key);
}

function isLoopbackHost(hostname) {
    const h = String(hostname).toLowerCase().replace(/^\[|\]$/g, '');
    return h === 'localhost' || h.endsWith('.localhost') || h === '::1' || /^127(\.\d{1,3}){3}$/.test(h);
}

// Parse a service URL the Launcher sends API keys or passwords to.
// http and https only, a host, no user:password@. Plain http is allowed
// (a Node on a LAN often has no certificate); callers warn about it for a
// remote host. Returns { url, loopback, plaintext } or { error }.
function checkServiceUrl(value) {
    if (typeof value !== 'string' || !value.trim() || value.length > 2048) {
        return { error: 'A URL is required.' };
    }
    let u;
    try {
        u = new URL(value.trim());
    } catch {
        return { error: `Not a valid URL: ${value.slice(0, 200)}` };
    }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') {
        return { error: 'Only http:// and https:// URLs are allowed.' };
    }
    if (!u.hostname) return { error: 'The URL has no host.' };
    if (u.username || u.password) return { error: 'The URL must not contain a user name or password.' };
    const loopback = isLoopbackHost(u.hostname);
    return { url: value.trim(), origin: u.origin, loopback, plaintext: u.protocol === 'http:' && !loopback };
}

// Whether saving `next` in place of `current` needs the user to confirm in
// a dialog the page cannot answer: the target is another machine and a
// different origin from the one already saved.
function needsConfirmation(current, next) {
    const n = checkServiceUrl(next);
    if (n.error || n.loopback) return false;
    const c = checkServiceUrl(current || '');
    return c.error ? true : c.origin !== n.origin;
}

// Set KEY=value in the text of a .env file, replacing the existing line or
// appending one. Refuses values that could add a line (CR, LF, NUL).
function setEnvValue(content, key, value) {
    if (!/^[A-Z_][A-Z0-9_]*$/.test(key)) throw new Error(`Invalid .env key: ${key}`);
    const v = String(value ?? '');
    if (/[\r\n\0]/.test(v)) throw new Error(`Refused to write ${key}: the value contains a line break.`);
    const text = String(content ?? '');
    const line = new RegExp(`^${key}=.*$`, 'm');
    if (line.test(text)) return text.replace(line, () => `${key}=${v}`);
    const sep = text === '' || text.endsWith('\n') ? '' : '\n';
    return `${text}${sep}${key}=${v}\n`;
}

module.exports = {
    realPathInside,
    isSafeModelName,
    isSafeCredentialKey,
    isLoopbackHost,
    checkServiceUrl,
    needsConfirmation,
    setEnvValue,
};
