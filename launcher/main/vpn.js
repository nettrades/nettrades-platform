// =============================================================================
// FILE: launcher/main/vpn.js
// PURPOSE:
//   The private network (WireGuard) of a Coordinator: the computers that
//   connect to it. Both programs need an administrator. The Launcher runs them
//   only where sudo asks nothing (-n), and else names the command for a
//   terminal: a password never passes through it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { execFile } = require('node:child_process');
const { resolvePrivilegedHelper } = require('../privileged-helper');
const { registerSafe, logSuccess, logError } = require('./context');

/** As an administrator: { ok, out, error, asks }. asks: sudo wants a password. */
const asAdministrator = (words) => new Promise((resolve) => {
    execFile('sudo', ['-n', ...words], { timeout: 30_000, encoding: 'utf8' }, (error, out, err) => {
        const said = (err || (error && error.message) || '').trim();
        resolve({ ok: !error, out, asks: /password is required|a terminal is required/.test(said), error: said.split('\n').at(-1) });
    });
});

/** What `wg show` says about each computer: { key, address, seen }. */
function peersOf(text) {
    return text.split(/^peer: /m).slice(1).map((part) => {
        const value = (name) => (new RegExp(`^\\s*${name}: (.+)$`, 'm').exec(part) || [])[1] || '';
        return { key: part.split('\n')[0].trim(), address: value('allowed ips'), seen: value('latest handshake') };
    });
}

registerSafe('vpn-peers', async () => {
    if (process.platform !== 'linux') return { success: false, error: 'A Coordinator on Linux looks after these computers.' };
    const r = await asAdministrator(['wg', 'show']);
    if (r.ok) return { success: true, peers: peersOf(r.out) };
    return { success: false, error: r.error, command: r.asks ? 'sudo wg show' : '' };
});

const validName = (name) => typeof name === 'string' && /^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$/.test(name);
const validIp = (ip) => /^(\d{1,3}\.){3}\d{1,3}$/.test(ip) || /^[0-9a-fA-F:]+$/.test(ip);

/** Runs the helper, which only an administrator can change (#191). */
async function change(action, name, ...more) {
    const helper = resolvePrivilegedHelper('wireguard-manager.sh');
    if (!helper.ok) return { success: false, error: helper.error };
    if (!validName(name)) return { success: false, error: 'The name may have letters, digits, dots, dashes and underscores, up to 32.' };
    const words = [helper.path, action, name, ...more];
    const r = await asAdministrator(words);
    if (r.ok) logSuccess(`Private network: ${action} ${name}`); else logError(`Private network: ${action} ${name} failed`);
    return r.ok ? { success: true } : { success: false, error: r.asks ? `it needs an administrator. In a terminal: sudo ${words.join(' ')}` : r.error };
}

registerSafe('vpn-add-peer', (_, name, ip) => {
    if (ip !== undefined && !(typeof ip === 'string' && validIp(ip))) return { success: false, error: 'That is not an address.' };
    return change('add', name, ...(ip ? [ip] : []));
});
registerSafe('vpn-remove-peer', (_, name) => change('remove', name));
