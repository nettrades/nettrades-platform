// =============================================================================
// FILE: launcher/test/wireguard-admin.test.js
// PURPOSE:
//   The private network (wireguard-admin.js): the key pair, the settings for a
//   device, and what the page says about a device and about the server. The
//   panel itself runs in test-e2e/web-wireguard.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { webcrypto } = require('node:crypto');
const { WHY, keyPair, second, settings, state, trouble } = require('../wireguard-admin');

const SERVER = { server_public_key: 'S=', subnet: '10.10.10.0/24' };

test('every reason of the server has words', () => {
    const program = fs.readFileSync(path.join(__dirname, '../../scripts/wireguard-console.py'), 'utf8');
    const codes = new Set([...program.matchAll(/Failed\("([a-z_]+)"/g)].map((m) => m[1]));
    assert.deepEqual([...codes].sort(), Object.keys(WHY).sort());
});

test('a key pair as WireGuard writes it, another one each time', async () => {
    const [one, two] = await Promise.all([keyPair(webcrypto.subtle), keyPair(webcrypto.subtle)]);
    for (const key of [one.mine, one.open]) assert.equal(Buffer.from(key, 'base64').length, 32);
    assert.match(one.open, /^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=$/);
    assert.notEqual(one.mine, two.mine);
    assert.notEqual(one.mine, one.open);
});

test('where no key can be made it says so, and makes none', async () => {
    assert.equal(await keyPair(null), null);
    assert.equal(await keyPair({ generateKey: async () => { throw new Error('NotSupportedError'); } }), null);
});

test('only the private network goes through the connection', () => {
    const text = settings({ mine: 'P=', address: '10.10.10.7', endpoint: 'c.example:51821', node: false, server: SERVER });
    assert.equal(text, '[Interface]\nPrivateKey = P=\nAddress = 10.10.10.7/32\n\n[Peer]\nPublicKey = S=\nEndpoint = c.example:51821\nAllowedIPs = 10.10.10.0/24\n');
    assert.ok(!settings({ mine: '', address: '10.10.10.7', endpoint: 'c.example:51821', node: true, server: SERVER }).includes('PrivateKey ='));
});

test('how a device is', () => {
    const at = Date.parse('2026-12-27T12:00:00Z');
    const seen = (minutes) => ({ state: 'on', seen: new Date(at - minutes * 60_000).toISOString() });
    assert.equal(state(seen(1), at)[0], '🟢 Connected');
    assert.match(state(seen(10), at)[0], /^Last contact: /);
    assert.equal(state({ state: 'on', seen: null }, at)[0], 'Never connected yet');
    assert.match(state({ state: 'waits' }, at)[0], /within a minute/);
    assert.deepEqual([state({ state: 'refused', address: '10.10.10.9' }, at)[1], state({ state: 'refused', address: '10.10.10.9' }, at)[0].includes('10.10.10.9')], [true, true]);
});

test('what is wrong with the network as a whole', () => {
    const well = { reported_at: '2026-12-27T12:00:00Z', silent: false, running: true, why: null };
    assert.equal(trouble(well), '');
    assert.match(trouble({ ...well, reported_at: null }), /hasn't said anything/);
    assert.match(trouble({ ...well, silent: true }), /any more/);
    assert.equal(trouble({ ...well, running: false, why: 'no_wireguard' }), WHY.no_wireguard);
    assert.equal(trouble({ ...well, running: false, why: 'something new' }), WHY.no_answer);
});

test('the network for computers, in a sentence', () => {
    const well = { on: true, running: true, why: null, count: 2, subnet: '10.100.0.0/16' };
    assert.deepEqual(second(well), ['On, with 2 computers: 10.100.0.0/16, UDP port 51820.', false]);
    assert.match(second({ ...well, count: 0 })[0], /no computer yet/);
    assert.match(second({ ...well, running: false })[0], /within a minute/);
    assert.deepEqual(second({ ...well, running: false, why: 'port_taken' }), [WHY.port_taken, true]);
    assert.equal(second({ ...well, on: false, count: 0 })[0], 'Off.');
    assert.match(second({ ...well, on: false })[0], /2 computers have an address in it and can't connect/);
    assert.match(state({ state: 'off' })[0], /is off/);
});
