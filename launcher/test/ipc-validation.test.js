// =============================================================================
// FILE: launcher/test/ipc-validation.test.js
// PURPOSE:
//   Security review H3: IPC handlers that act on their arguments must check
//   them. Unit tests for ipc-validate.js, plus checks that main.js wires the
//   validators into delete-model, load-model, the .env writers, the URL
//   handlers and the credential handlers, and that run-install always
//   resolves (L4).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const v = require('../ipc-validate');

const mainSrc = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');

function handlerBody(channel) {
    const start = mainSrc.indexOf(`registerSafe('${channel}'`);
    assert.ok(start >= 0, `main.js registers ${channel}`);
    const next = mainSrc.indexOf('\nregisterSafe(', start + 1);
    return mainSrc.slice(start, next < 0 ? undefined : next);
}

test('realPathInside allows only paths strictly inside the models folder', (t) => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-ipc-'));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const models = path.join(root, 'models');
    const outside = path.join(root, 'precious');
    fs.mkdirSync(models);
    fs.mkdirSync(outside);
    fs.writeFileSync(path.join(models, 'a.gguf'), 'x');
    fs.mkdirSync(path.join(models, 'hf-model'));
    fs.symlinkSync(outside, path.join(models, 'escape'));

    assert.strictEqual(v.realPathInside(path.join(models, 'a.gguf'), models), fs.realpathSync(path.join(models, 'a.gguf')));
    assert.ok(v.realPathInside(path.join(models, 'hf-model'), models));
    for (const bad of [
        '/',
        os.homedir(),
        models,
        `${models}/`,
        path.join(models, '..', 'precious'),
        path.join(models, 'escape'),
        path.join(models, 'missing.gguf'),
        '',
        null,
        42,
    ]) {
        assert.strictEqual(v.realPathInside(bad, models), null, String(bad));
    }
});

test('isSafeModelName refuses names that could break a .env line or a path', () => {
    for (const ok of ['llama-3.1-8b-instruct.Q4_K_M.gguf', 'Qwen2.5-7B', 'model_1']) assert.ok(v.isSafeModelName(ok), ok);
    for (const bad of ['a.gguf\nINJECTED=1', 'a.gguf\rX=1', 'A=B.gguf', '../x.gguf', '.hidden', '..', 'a b.gguf', '', 'x'.repeat(201), null]) {
        assert.ok(!v.isSafeModelName(bad), JSON.stringify(bad));
    }
});

test('isSafeCredentialKey refuses keys that change the URL path', () => {
    for (const ok of ['LANGGRAPH_API_KEY', 'odoo.admin', 'key-1']) assert.ok(v.isSafeCredentialKey(ok), ok);
    for (const bad of ['..', '.', 'a/b', '../../web/session', 'a?x=1', 'a#b', 'a%2f', '', 'k'.repeat(129), null]) {
        assert.ok(!v.isSafeCredentialKey(bad), JSON.stringify(bad));
    }
});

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

test('setEnvValue replaces or appends one line and refuses line breaks', () => {
    assert.strictEqual(v.setEnvValue('A=1\nMODEL_NAME=old\nB=2\n', 'MODEL_NAME', 'new.gguf'), 'A=1\nMODEL_NAME=new.gguf\nB=2\n');
    assert.strictEqual(v.setEnvValue('A=1', 'X', 'y'), 'A=1\nX=y\n');
    assert.strictEqual(v.setEnvValue('', 'X', 'y'), 'X=y\n');
    assert.strictEqual(v.setEnvValue('X=1\n', 'X', '$&$1'), 'X=$&$1\n', 'no replacement patterns');
    assert.strictEqual(v.setEnvValue('XY=1\n', 'X', '2'), 'XY=1\nX=2\n', 'whole key only');
    for (const bad of ['a\nINJECTED=1', 'a\rB=1', 'a\0']) assert.throws(() => v.setEnvValue('', 'X', bad), /line break/);
    assert.throws(() => v.setEnvValue('', 'x=1\nY', 'v'), /Invalid .env key/);
});

test('main.js wires the validators into the handlers', () => {
    assert.match(handlerBody('delete-model'), /realPathInside\(/);
    const load = handlerBody('load-model');
    assert.match(load, /realPathInside\(/);
    assert.match(load, /isSafeModelName\(/);
    // get-credential-value was removed (#166); rotate-credential remains.
    for (const ch of ['rotate-credential']) {
        const body = handlerBody(ch);
        assert.match(body, /isSafeCredentialKey\(/, ch);
        assert.match(body, /encodeURIComponent\(key\)/, ch);
    }
    for (const ch of ['save-hub-config', 'save-server-url', 'run-install']) {
        assert.match(handlerBody(ch), /approveServiceUrl\(/, ch);
    }
    // Every write of .env content goes through setEnvValue.
    assert.doesNotMatch(mainSrc, /(content|envContent)\s*\+=\s*`/, 'no hand-appended .env lines');
    assert.doesNotMatch(mainSrc, /(content|envContent)\.replace\(/, 'no hand-replaced .env lines');
});

test('run-install resolves when the profile or domain is invalid (L4)', () => {
    const body = handlerBody('run-install');
    const promise = body.slice(body.indexOf('new Promise('));
    assert.doesNotMatch(promise, /return \{ success: false/, 'a bare return inside the Promise never resolves it');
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
