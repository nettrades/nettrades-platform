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
const net = require('net');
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

// True only for loopback IP literals (127.0.0.0/8, ::1). A NAME, even
// "localhost" or "*.localhost", is never trusted without resolving it: many
// resolvers send *.localhost to DNS, which can answer with any address
// (security fix verification N1). Use classifyHost() for names.
function isLoopbackHost(hostname) {
    const h = String(hostname).toLowerCase().replace(/^\[|\]$/g, '');
    // net.isIP rejects out-of-range or zero-padded octets (127.999.999.999,
    // 127.000.000.001), which the old regex accepted.
    return h === '::1' || (net.isIP(h) === 4 && inV4(h, '127.0.0.0', 8));
}

function ipv4ToInt(ip) {
    return ip.split('.').reduce((n, part) => (n << 8) + Number(part), 0) >>> 0;
}

function inV4(ip, base, bits) {
    const mask = bits === 0 ? 0 : (0xffffffff << (32 - bits)) >>> 0;
    return (ipv4ToInt(ip) & mask) === (ipv4ToInt(base) & mask);
}

// Where an IP address is: 'loopback' (this computer), 'private' (a local
// network: RFC 1918, link-local, CGNAT/VPN ranges, IPv6 ULA and link-local)
// or 'public'. Anything that is not an IP address is 'public'.
function classifyAddress(address) {
    let ip = String(address ?? '').toLowerCase().replace(/^\[|\]$/g, '').replace(/%.*$/, '');
    const mapped = ip.match(/^::ffff:(\d{1,3}(?:\.\d{1,3}){3})$/);
    if (mapped) ip = mapped[1];
    const kind = net.isIP(ip);
    if (kind === 4) {
        if (inV4(ip, '127.0.0.0', 8)) return 'loopback';
        if (inV4(ip, '10.0.0.0', 8) || inV4(ip, '172.16.0.0', 12) || inV4(ip, '192.168.0.0', 16)
            || inV4(ip, '169.254.0.0', 16) || inV4(ip, '100.64.0.0', 10)) return 'private';
        return 'public';
    }
    if (kind === 6) {
        if (ip === '::1') return 'loopback';
        const first = parseInt(ip.split(':')[0] || '0', 16);
        if ((first & 0xfe00) === 0xfc00 || (first & 0xffc0) === 0xfe80) return 'private';
        return 'public';
    }
    return 'public';
}

// Where a host is, for deciding whether plain http is acceptable. IP
// literals are classified directly; names are looked up with `lookup`
// (dns.promises.lookup by default) and the widest scope of all their
// addresses wins, so a name with any public address counts as public.
// A name that does not resolve is 'unresolved'.
async function classifyHost(hostname, lookup = require('dns').promises.lookup) {
    const h = String(hostname ?? '').toLowerCase().replace(/^\[|\]$/g, '');
    if (!h) return 'unresolved';
    // No special case for "localhost" names (N1): they are resolved like any
    // other name and count as loopback only if every address is loopback.
    if (net.isIP(h)) return classifyAddress(h);
    let addresses;
    try {
        addresses = await lookup(h, { all: true });
    } catch {
        return 'unresolved';
    }
    if (!Array.isArray(addresses) || addresses.length === 0) return 'unresolved';
    const scopes = addresses.map((a) => classifyAddress(a.address));
    if (scopes.includes('public')) return 'public';
    if (scopes.includes('private')) return 'private';
    return 'loopback';
}

// Parse a service URL the Launcher sends API keys or passwords to.
// http and https only, a host, no user:password@. Whether plain http is
// acceptable depends on where the host is (see classifyHost and
// approveServiceUrl in main.js). Returns { url, origin, hostname, loopback,
// plaintext } or { error }.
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
    return { url: value.trim(), origin: u.origin, hostname: u.hostname, loopback, plaintext: u.protocol === 'http:' && !loopback };
}

// Whether a checked service URL may be used given where its host is
// (classifyHost). Plain http is allowed only to this computer: anything on
// a local network, a VPN or the internet must use https, so API keys and
// passwords never cross a network unencrypted (#192). Returns null when the
// URL may be used, otherwise the reason to show.
function plainHttpRefusal(label, checked, scope) {
    if (!checked.plaintext || scope === 'loopback') return null;
    if (scope === 'unresolved') {
        return `${label}: cannot find ${checked.hostname}. Check the address, or use https://.`;
    }
    return `${label}: ${checked.hostname} is not this computer, so it needs https://. `
        + 'Plain http:// is only allowed for this computer.';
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
    classifyAddress,
    classifyHost,
    checkServiceUrl,
    plainHttpRefusal,
    needsConfirmation,
    setEnvValue,
};
