'use strict';
// =============================================================================
// Issue #166: the Launcher uses only Coordinator settings that are really
// configured, and secret values never reach the Launcher page.
//
//   - coordinator-settings.js (no Electron): requiredSetting() refuses
//     missing, empty and placeholder values instead of falling back to a
//     default password.
//   - main.js, preload.js and index.html are checked in their source text,
//     as other tests here do (they need Electron or a browser to run).
// =============================================================================
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { requiredSetting, PLACEHOLDERS } = require('../coordinator-settings');

const ROOT = path.join(__dirname, '..');
const read = (f) => fs.readFileSync(path.join(ROOT, f), 'utf8');
const mainSrc = read('main.js');

// The text of one registerSafe('<channel>', ...) handler in main.js.
function handlerBody(channel) {
    const start = mainSrc.indexOf(`registerSafe('${channel}'`);
    assert.ok(start >= 0, `main.js registers ${channel}`);
    const next = mainSrc.indexOf('\nregisterSafe(', start + 1);
    return mainSrc.slice(start, next < 0 ? undefined : next);
}

test('requiredSetting returns a configured value', () => {
    assert.strictEqual(requiredSetting({ X: 's3cret-Value' }, 'X'), 's3cret-Value');
});

test('requiredSetting refuses missing and empty values, naming the setting', () => {
    for (const env of [{}, { X: '' }, { X: '   ' }, { X: undefined }, { X: null }]) {
        assert.throws(() => requiredSetting(env, 'X'), /X is not set/);
    }
});

test('requiredSetting refuses placeholders, whatever their case', () => {
    for (const p of ['admin', 'ADMIN', 'changeit', 'ChangeMe', 'password', ' admin ']) {
        assert.throws(() => requiredSetting({ X: p }, 'X'), /X is a placeholder/, p);
    }
    assert.ok(Object.isFrozen(PLACEHOLDERS));
});

test('coordinator-settings.js is packaged', () => {
    const pkg = JSON.parse(read('package.json'));
    assert.ok(pkg.build.files.includes('coordinator-settings.js'));
});

test('main.js has no default password left', () => {
    assert.doesNotMatch(mainSrc, /'ODOO_ADMIN_PASSWORD',\s*'admin'/);
    assert.doesNotMatch(mainSrc, /ODOO_ADMIN_PASSWORD\s*\|\|\s*'admin'/);
    assert.doesNotMatch(mainSrc, /\?\s*match\[1\]\s*:\s*'admin'/);
    // The computers and the tokens come from the Coordinator itself: no
    // Odoo call and no Odoo setting.
    for (const ch of ['get-platform-gpus', 'list-tokens', 'create-token', 'revoke-token']) {
        assert.doesNotMatch(handlerBody(ch), /\/jsonrpc|ODOO_|gpu\.node|:8090/, ch);
    }
    assert.doesNotMatch(mainSrc, /\/jsonrpc|gpu\.node/);
    const auth = mainSrc.slice(mainSrc.indexOf('async function getOdooAuthToken'));
    assert.match(auth.slice(0, 1500), /requiredSetting\(/);
});

test('no handler returns a secret value to the page', () => {
    assert.ok(!mainSrc.includes("registerSafe('get-credential-value'"));
    assert.ok(!read('preload.js').includes('get-credential-value'));
    assert.ok(!read('preload.js').includes('getCredentialValue'));
    const html = require('./page-source').pageSource();
    assert.ok(!html.includes('getCredentialValue'));
    assert.ok(!html.includes('viewCredential('));
});

test('rotate-credential makes the new value in the main process', () => {
    const body = handlerBody('rotate-credential');
    assert.match(body, /registerSafe\('rotate-credential', async \(event, key\) =>/);
    assert.match(body, /crypto\.randomBytes\(/);
    assert.match(body, /isSafeCredentialKey\(/);
    assert.match(body, /encodeURIComponent\(key\)/);
    assert.doesNotMatch(body, /return \{[^}]*value/, 'the new value is not returned');
    assert.match(read('preload.js'), /rotateCredential: \(key\) => ipcRenderer\.invoke\('rotate-credential', key\)/);
    assert.ok(!require('./page-source').pageSource().includes('rotateCredential(key, '));
});
