// =============================================================================
// FILE: launcher/test/ipc-validation.test.js
// PURPOSE:
//   IPC handlers that act on their arguments must check them. Unit tests for
//   ipc-validate.js, plus checks that the main process uses the validators in
//   the handlers of addresses, and takes no path from the page. What the Deploy tab accepts is in deploy-control.test.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');

const v = require('../ipc-validate');

const mainSrc = require('./page-source').mainSource();

function handlerBody(channel) {
    const start = mainSrc.indexOf(`registerSafe('${channel}'`);
    assert.ok(start >= 0, `main.js registers ${channel}`);
    const next = mainSrc.indexOf('\nregisterSafe(', start + 1);
    return mainSrc.slice(start, next < 0 ? undefined : next);
}

test('checkServiceUrl allows http(s) only, and flags plain http to a remote host', () => {
    for (const bad of ['file:///etc/passwd', 'javascript:alert(1)', 'ftp://x', 'http://', 'not a url', 'http://u:p@host', '', null]) {
        assert.ok(v.checkServiceUrl(bad).error, JSON.stringify(bad));
    }
    // N1 (fix verification, 16 Dec 2026): a NAME is never trusted as this
    // computer without resolving it, not even "localhost"; only IP literals
    // are. approveServiceUrl() resolves the name with classifyHost().
    assert.deepStrictEqual(
        [v.checkServiceUrl('http://localhost:8000').loopback, v.checkServiceUrl('http://localhost:8000').plaintext],
        [false, true],
    );
    assert.strictEqual(v.checkServiceUrl('http://evil.localhost:48888').loopback, false);
    assert.strictEqual(v.checkServiceUrl('http://127.0.0.1:8069').loopback, true);
    assert.strictEqual(v.checkServiceUrl('http://[::1]:8000').loopback, true);
    const lan = v.checkServiceUrl('http://192.168.1.10:8000');
    assert.ok(!lan.error && !lan.loopback && lan.plaintext, 'LAN over http works, flagged as plaintext');
    const pub = v.checkServiceUrl('https://hub.example.org');
    assert.ok(!pub.error && !pub.loopback && !pub.plaintext);
});

test('needsConfirmation: only a change to another machine needs the user', () => {
    assert.strictEqual(v.needsConfirmation('http://127.0.0.1:8090', 'http://127.0.0.1:8080'), false);
    // A name is not proven local until it is resolved (approveServiceUrl
    // returns before this when classifyHost says loopback).
    assert.strictEqual(v.needsConfirmation('http://localhost:8090', 'http://evil.localhost:8080'), true);
    assert.strictEqual(v.needsConfirmation('https://hub.example.org', 'https://hub.example.org/v1'), false);
    assert.strictEqual(v.needsConfirmation('http://localhost:8000', 'https://evil.example'), true);
    assert.strictEqual(v.needsConfirmation('https://hub.example.org', 'https://evil.example'), true);
    assert.strictEqual(v.needsConfirmation(undefined, 'http://192.168.1.10'), true);
});

test('classifyAddress tells this computer, the local network and the internet apart', () => {
    const cases = {
        loopback: ['127.0.0.1', '127.8.9.10', '::1', '[::1]', '::ffff:127.0.0.1'],
        private: ['10.0.0.5', '172.16.0.1', '172.31.255.254', '192.168.1.10', '169.254.1.1', '100.64.0.1',
            '100.127.255.254', 'fd12:3456::1', 'fc00::1', 'fe80::1', 'fe80::1%eth0', '::ffff:192.168.1.10'],
        public: ['8.8.8.8', '172.15.255.255', '172.32.0.1', '192.169.0.1', '100.63.255.255', '100.128.0.1',
            '11.0.0.1', '2606:4700::1111', '::ffff:8.8.8.8', 'not-an-ip', '', null],
    };
    for (const [scope, list] of Object.entries(cases)) {
        for (const ip of list) assert.strictEqual(v.classifyAddress(ip), scope, String(ip));
    }
});

test('classifyHost resolves names; any public address makes the host public', async () => {
    const dns = {
        localhost: [{ address: '127.0.0.1' }, { address: '::1' }], // resolved like any name (N1)
        'node.local': [{ address: '192.168.1.20' }],
        'hub.example.org': [{ address: '203.0.113.7' }],
        'split.example': [{ address: '10.0.0.2' }, { address: '203.0.113.8' }],
        'me.example': [{ address: '127.0.0.1' }],
    };
    const lookup = async (h) => {
        if (!dns[h]) throw new Error('ENOTFOUND');
        return dns[h];
    };
    assert.strictEqual(await v.classifyHost('localhost', lookup), 'loopback');
    assert.strictEqual(await v.classifyHost('[::1]', lookup), 'loopback');
    assert.strictEqual(await v.classifyHost('192.168.1.10', lookup), 'private');
    assert.strictEqual(await v.classifyHost('node.local', lookup), 'private');
    assert.strictEqual(await v.classifyHost('hub.example.org', lookup), 'public');
    assert.strictEqual(await v.classifyHost('split.example', lookup), 'public');
    assert.strictEqual(await v.classifyHost('me.example', lookup), 'loopback');
    assert.strictEqual(await v.classifyHost('missing.example', lookup), 'unresolved');
    assert.strictEqual(await v.classifyHost('', lookup), 'unresolved');
});

test('approveServiceUrl refuses plain http to a host that is not this computer', () => {
    const start = mainSrc.indexOf('async function approveServiceUrl(');
    const body = mainSrc.slice(start, mainSrc.indexOf('\n}\n', start));
    assert.match(body, /classifyHost\(/);
    // #192: the decision is plainHttpRefusal(), tested below.
    assert.match(body, /plainHttpRefusal\(/);
    assert.doesNotMatch(body, /scope !== 'private'/);
});

test('plainHttpRefusal: plain http only to this computer (#192)', () => {
    const lan = v.checkServiceUrl('http://192.168.1.10:8000');
    // A local network, a VPN address, the internet, or a name that does not
    // resolve: all refused, each with a reason that says to use https.
    for (const scope of ['private', 'public', 'unresolved']) {
        const why = v.plainHttpRefusal('Server URL', lan, scope);
        assert.ok(why && /https:\/\//.test(why), `${scope}: ${why}`);
    }
    // This computer: allowed.
    assert.strictEqual(v.plainHttpRefusal('Server URL', v.checkServiceUrl('http://localhost:8090'), 'loopback'), null);
    // https: allowed wherever it is; the certificate protects it.
    for (const scope of ['private', 'public']) {
        assert.strictEqual(v.plainHttpRefusal('Server URL', v.checkServiceUrl('https://10.8.0.1:8443'), scope), null);
    }
});

test('main.js wires the validators into the handlers', () => {
    // Nothing deletes or chooses a file by a path that the page sends.
    assert.doesNotMatch(mainSrc, /registerSafe\('(delete-model|load-model|import-model|show-dialog)'/);
    assert.match(mainSrc, /registerSafe\('upload-model'/, 'models are added with the file picker of the main process');
    assert.match(handlerBody('save-hub-config'), /approveServiceUrl\(/);
    // The address is changed in one place, whoever asks.
    for (const ch of ['save-server-url', 'sign-in-begin']) assert.match(handlerBody(ch), /chooseServerUrl\(/, ch);
    assert.match(mainSrc, /async function chooseServerUrl\(url\) \{[^}]*\}?[^}]*const approved = await approveServiceUrl\(/);
    assert.strictEqual(mainSrc.match(/changeConfig\(\{ proxyUrl/g).length, 1);
    // The Launcher never writes .env: the installer and scripts/modules.py do.
    assert.doesNotMatch(mainSrc, /writeFile(Sync)?\(\s*ENV_FILE/);
    assert.doesNotMatch(mainSrc, /(content|envContent)\s*\+=\s*`/, 'no hand-appended .env lines');
    assert.doesNotMatch(mainSrc, /(content|envContent)\.replace\(/, 'no hand-replaced .env lines');
});

test('N1: *.localhost and localhost are resolved, not trusted by name', async () => {
    const to = (...ips) => async () => ips.map((address) => ({ address }));
    assert.notStrictEqual(await v.classifyHost('evil.localhost', to('192.0.2.2')), 'loopback');
    assert.strictEqual(await v.classifyHost('evil.localhost', to('192.0.2.2')), 'public');
    assert.strictEqual(await v.classifyHost('localhost', to('127.0.0.1', '::1')), 'loopback');
    assert.strictEqual(await v.classifyHost('localhost', to('10.0.0.5')), 'private');
    assert.strictEqual(await v.classifyHost('app.localhost', to('127.0.0.1')), 'loopback');
    assert.strictEqual(v.isLoopbackHost('localhost'), false);
    assert.strictEqual(v.isLoopbackHost('evil.localhost'), false);
    assert.strictEqual(v.isLoopbackHost('127.0.0.1'), true);
    assert.strictEqual(v.isLoopbackHost('[::1]'), true);
});

test('isLoopbackHost accepts only valid loopback IP literals (review follow-up)', () => {
    for (const ok of ['127.0.0.1', '127.255.255.254', '::1', '[::1]']) assert.strictEqual(v.isLoopbackHost(ok), true, ok);
    for (const bad of ['127.999.999.999', '127.000.000.001', '127.1', '128.0.0.1', 'localhost', '::2']) {
        assert.strictEqual(v.isLoopbackHost(bad), false, bad);
    }
});
