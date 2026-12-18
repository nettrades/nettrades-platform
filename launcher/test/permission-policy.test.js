'use strict';
// =============================================================================
// Issue #164: the Launcher's permission policy and Electron fuses.
//
//   - permission-policy.js decides, without Electron, which web permissions
//     the Launcher page may use: clipboard writes from its own page, nothing
//     else.
//   - main.js must install the policy on the window's session (checked in
//     the source text, as other tests here do: main.js needs Electron to run).
//   - package.json build.electronFuses must keep the values electron-builder
//     writes into the packaged binary.
// =============================================================================
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { appPageUrl } = require('../window-guard');
const { ALLOWED_PERMISSIONS, isPermissionAllowed } = require('../permission-policy');

const APP = appPageUrl('/opt/NETTRADES Launcher/resources/app.asar/index.html');
const ROOT = path.join(__dirname, '..');

test('clipboard writes from the app page are allowed', () => {
    assert.ok(isPermissionAllowed('clipboard-sanitized-write', APP, APP, 'linux'));
    assert.ok(isPermissionAllowed('clipboard-sanitized-write', APP + '#tokens', APP, 'linux'));
});

test('clipboard writes from any other page are refused', () => {
    for (const u of ['https://example.com/', 'file:///tmp/evil.html', 'about:blank', '', null, undefined]) {
        assert.ok(!isPermissionAllowed('clipboard-sanitized-write', u, APP, 'linux'), String(u));
    }
});

test('every other permission is refused, even from the app page', () => {
    for (const p of [
        'clipboard-read', 'media', 'mediaKeySystem', 'geolocation', 'notifications', 'midi', 'midiSysex',
        'pointerLock', 'fullscreen', 'openExternal', 'window-management', 'unknown', 'hid', 'serial', 'usb',
        'idle-detection', 'display-capture', 'storage-access', 'top-level-storage-access', 'fileSystem',
        '', null, undefined,
    ]) {
        assert.ok(!isPermissionAllowed(p, APP, APP, 'linux'), String(p));
    }
});

test('the allow list is exactly the clipboard write and cannot be changed at run time', () => {
    assert.deepStrictEqual([...ALLOWED_PERMISSIONS], ['clipboard-sanitized-write']);
    assert.ok(Object.isFrozen(ALLOWED_PERMISSIONS));
});

test('main.js installs the policy on the window session', () => {
    const src = fs.readFileSync(path.join(ROOT, 'main.js'), 'utf8');
    assert.match(src, /require\('\.\/permission-policy'\)/);
    assert.match(src, /\.setPermissionRequestHandler\(/);
    assert.match(src, /\.setPermissionCheckHandler\(/);
    assert.match(src, /\.setDevicePermissionHandler\(/);
});

test('permission-policy.js is packaged', () => {
    const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
    assert.ok(pkg.build.files.includes('permission-policy.js'));
});

test('package.json sets the Electron fuses', () => {
    const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
    assert.deepStrictEqual(pkg.build.electronFuses, {
        runAsNode: false,
        enableCookieEncryption: true,
        enableNodeOptionsEnvironmentVariable: false,
        enableNodeCliInspectArguments: false,
        enableEmbeddedAsarIntegrityValidation: true,
        onlyLoadAppFromAsar: true,
        // Stays on (Electron's default) until the page is served from a custom
        // app:// protocol: with it off, loadFile() cannot read index.html from
        // app.asar (ERR_FILE_NOT_FOUND, seen in a packaged build).
        grantFileProtocolExtraPrivileges: true,
    });
    // onlyLoadAppFromAsar needs the app packed into app.asar.
    assert.notStrictEqual(pkg.build.asar, false);
});
