'use strict';
// Application keys for the NODE's local API (#178): the Launcher side.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const appKeys = require('../app-keys');
const { pageSource } = require('./page-source');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const NOW = Date.parse('2026-12-18T09:00:00Z');

test('a valid request becomes the daemon body', () => {
    const r = appKeys.createBody({ name: ' editor ', scopes: ['inference', 'models:read'], expiresInDays: 30 }, NOW);
    assert.deepStrictEqual(r, {
        ok: true,
        body: { name: 'editor', scopes: ['inference', 'models:read'], expires_at: '2027-01-17T09:00:00.000Z' },
    });
    const files = appKeys.createBody({ name: 'agent', scopes: ['agents', 'inference'], expiresInDays: 0 }, NOW);
    assert.deepStrictEqual(files.body.scopes, ['inference', 'agents']);
    const never = appKeys.createBody({ name: 'cli', scopes: ['models:read'], expiresInDays: 0 }, NOW);
    assert.deepStrictEqual(never, { ok: true, body: { name: 'cli', scopes: ['models:read'] } });
});

test('bad requests are refused before they reach the daemon', () => {
    const bad = [
        null, 'x', [], {},
        { name: '', scopes: ['inference'] },
        { name: 'x'.repeat(65), scopes: ['inference'] },
        { name: 'a\nb', scopes: ['inference'] },
        { name: 'ok', scopes: [] },
        { name: 'ok', scopes: ['admin'] },
        { name: 'ok', scopes: 'inference' },
        { name: 'ok', scopes: ['inference'], expiresInDays: 7 },
        { name: 'ok', scopes: ['inference'], expiresInDays: -1 },
        { name: 'ok', scopes: ['inference'], extra: true },
    ];
    for (const b of bad) {
        const r = appKeys.createBody(b, NOW);
        assert.strictEqual(r.ok, false, `should refuse ${JSON.stringify(b)}`);
        assert.ok(r.error);
    }
});

test('only key IDs the daemon makes are accepted for revoking', () => {
    assert.ok(appKeys.validId('0123456789abcdef'));
    for (const id of ['', '../x', '0123456789ABCDEF', '0123', 'zzzzzzzzzzzzzzzz', 7, null]) {
        assert.strictEqual(appKeys.validId(id), false, String(id));
    }
});

test('the three IPC channels are wired through preload and main', () => {
    const pre = read('preload.js');
    const main = require('./page-source').mainSource();
    assert.ok(require('./page-source').offers('nodeKeysList', 'node-keys-list'));
    assert.ok(require('./page-source').offers('nodeKeyCreate', 'node-key-create'));
    assert.ok(require('./page-source').offers('nodeKeyRevoke', 'node-key-revoke'));
    for (const ch of ['node-keys-list', 'node-key-create', 'node-key-revoke']) {
        assert.match(main, new RegExp(`registerSafe\\('${ch}'`));
    }
    // The create handler checks the request with app-keys.js first.
    assert.match(main, /registerSafe\('node-key-create'[\s\S]{0,400}appKeys\.createBody\(/);
    assert.match(main, /registerSafe\('node-key-revoke'[\s\S]{0,300}appKeys\.validId\(/);
});

test('the key is never logged by main.js', () => {
    const main = require('./page-source').mainSource();
    const i = main.indexOf("registerSafe('node-keys-list'");
    const block = main.slice(i, main.indexOf("registerSafe('node-key-revoke'", i) + 600);
    assert.ok(i > 0);
    assert.doesNotMatch(block, /log(Error|Info|Warn)?\(|console\./);
});

test('the page shows the new key once and keeps it nowhere', () => {
    const connect = read('page/connect.js');
    assert.match(connect, /fill\(fresh, h\('strong', \{\}, 'Copy this key now\. It is not shown again\.'\), h\('code', \{\}, r\.data\.key\)/);
    assert.match(connect, /action\('Done', \(\) => \{ fill\(fresh\); fresh\.hidden = true; \}\)/);
    // The answer with the key is a local value of the function that made it.
    assert.strictEqual((connect.match(/\.data\.key\b/g) || []).length, 3, 'looked at, shown, and given to Copy');
    assert.doesNotMatch(pageSource(), /localStorage|sessionStorage|indexedDB/);
    assert.match(connect, /addressCard\(\), keysCard\(\), namesCard\(\), formatsCard\(\)/);
});

// A module main.js requires but the installer leaves out stops the packaged
// Launcher at start-up, while every test from the source tree still passes.
test('every local module main.js requires is packaged', () => {
    const pkg = JSON.parse(read('package.json'));
    const required = [...require('./page-source').mainSource().matchAll(/require\('\.\.?\/([^']+)'\)/g)].map((m) => m[1].endsWith('.js') ? m[1] : m[1] + '.js');
    const packaged = (f) => pkg.build.files.includes(f) || (f.includes('/') && pkg.build.files.includes(`${f.split('/')[0]}/**`));
    assert.ok(required.length > 40, `${required.length} modules`);
    const missing = required.filter((f) => ![f, `main/${f}`].some((name) => packaged(name) && fs.existsSync(path.join(__dirname, '..', name))));
    assert.deepStrictEqual(missing, []);
});
