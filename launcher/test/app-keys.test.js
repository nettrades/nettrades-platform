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
    const main = read('main.js');
    assert.match(pre, /nodeKeysList:\s*\(\)\s*=>\s*ipcRenderer\.invoke\('node-keys-list'\)/);
    assert.match(pre, /nodeKeyCreate:\s*\(req\)\s*=>\s*ipcRenderer\.invoke\('node-key-create',\s*req\)/);
    assert.match(pre, /nodeKeyRevoke:\s*\(id\)\s*=>\s*ipcRenderer\.invoke\('node-key-revoke',\s*id\)/);
    for (const ch of ['node-keys-list', 'node-key-create', 'node-key-revoke']) {
        assert.match(main, new RegExp(`registerSafe\\('${ch}'`));
    }
    // The create handler checks the request with app-keys.js first.
    assert.match(main, /registerSafe\('node-key-create'[\s\S]{0,400}appKeys\.createBody\(/);
    assert.match(main, /registerSafe\('node-key-revoke'[\s\S]{0,300}appKeys\.validId\(/);
});

test('the key is never logged by main.js', () => {
    const main = read('main.js');
    const i = main.indexOf("registerSafe('node-keys-list'");
    const block = main.slice(i, main.indexOf("registerSafe('node-key-revoke'", i) + 600);
    assert.ok(i > 0);
    assert.doesNotMatch(block, /log(Error|Info|Warn)?\(|console\./);
});

test('the page shows keys with textContent only, the new key once, and no inline handlers', () => {
    // The page's script is page.js since #195 (Content Security Policy);
    // pageSource() reads index.html and page.js together.
    const html = pageSource();
    assert.match(html, /function renderNodeKeysSection\(/);
    const i = html.indexOf('function renderNodeKeysSection(');
    const j = html.indexOf('// ─── end of application keys', i);
    assert.ok(j > i, 'the section ends with its marker comment');
    const block = html.slice(i, j);
    assert.doesNotMatch(block, /innerHTML|insertAdjacentHTML|outerHTML/);
    assert.doesNotMatch(block, /\son[a-z]+=/);
    assert.doesNotMatch(block, /localStorage|sessionStorage/);
    assert.match(block, /shown once/i);
    // The keys are on the screen for other programs, "Connect apps".
    const connect = html.slice(html.indexOf('views.connect = function()'), html.indexOf('function connectCard('));
    assert.match(connect, /container\.append\([^)]*renderNodeAddressSection\(\), renderNodeKeysSection\(\)/);
});

// A module main.js requires but the installer leaves out stops the packaged
// Launcher at start-up, while every test from the source tree still passes.
test('every local module main.js requires is packaged', () => {
    const pkg = JSON.parse(read('package.json'));
    const required = [...read('main.js').matchAll(/require\('\.\/([^']+)'\)/g)].map((m) => m[1].endsWith('.js') ? m[1] : m[1] + '.js');
    const missing = required.filter((f) => !pkg.build.files.includes(f));
    assert.deepStrictEqual(missing, []);
});
