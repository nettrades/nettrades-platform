'use strict';
const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const up = require('../updater');

const noFile = () => { throw Object.assign(new Error('ENOENT'), { code: 'ENOENT' }); };
const fileSays = (text) => (p) => {
    assert.strictEqual(p, path.join('/res', 'package-type'));
    return text;
};

test('auto-update is off for a development run', () => {
    const r = up.updateSupport({ isPackaged: false, platform: 'win32', env: {}, resourcesPath: '/res', readFile: noFile });
    assert.strictEqual(r.enabled, false);
    assert.match(r.reason, /not packaged/);
});

test('NETTRADES_DISABLE_AUTO_UPDATE=1 turns it off; other values do not', () => {
    assert.strictEqual(up.updateSupport({ isPackaged: true, platform: 'win32', env: { NETTRADES_DISABLE_AUTO_UPDATE: '1' }, readFile: noFile }).enabled, false);
    assert.strictEqual(up.updateSupport({ isPackaged: true, platform: 'win32', env: { NETTRADES_DISABLE_AUTO_UPDATE: '0' }, readFile: noFile }).enabled, true);
});

test('Windows: NSIS install updates, the portable .exe does not', () => {
    assert.deepStrictEqual(up.updateSupport({ isPackaged: true, platform: 'win32', env: {}, resourcesPath: 'C:\\res', readFile: noFile }), { enabled: true });
    const r = up.updateSupport({ isPackaged: true, platform: 'win32', env: { PORTABLE_EXECUTABLE_DIR: 'D:\\' }, readFile: noFile });
    assert.strictEqual(r.enabled, false);
    assert.match(r.reason, /portable/);
});

test('macOS packaged app updates', () => {
    assert.deepStrictEqual(up.updateSupport({ isPackaged: true, platform: 'darwin', env: {}, resourcesPath: '/res', readFile: noFile }), { enabled: true });
});

test('Linux: AppImage updates; .deb and a bare unpacked dir do not', () => {
    // With a release signing key built in (#193; without one Linux updates
    // stay off, tested in update-signature.test.js).
    const signingKey = 'test-key';
    assert.deepStrictEqual(up.updateSupport({ isPackaged: true, platform: 'linux', env: { APPIMAGE: '/home/u/NETTRADES.AppImage' }, resourcesPath: '/res', readFile: noFile, signingKey }), { enabled: true });
    const deb = up.updateSupport({ isPackaged: true, platform: 'linux', env: { APPIMAGE: '/x.AppImage' }, resourcesPath: '/res', readFile: fileSays('deb\n') });
    assert.strictEqual(deb.enabled, false);
    assert.match(deb.reason, /\.deb package/);
    const dir = up.updateSupport({ isPackaged: true, platform: 'linux', env: {}, resourcesPath: '/res', readFile: noFile });
    assert.strictEqual(dir.enabled, false);
    assert.match(dir.reason, /AppImage/);
});

test('packageType ignores junk and a missing resources path', () => {
    assert.strictEqual(up.packageType('/res', { readFile: fileSays('rpm') }), 'rpm');
    assert.strictEqual(up.packageType('/res', { readFile: fileSays('../../etc') }), null);
    assert.strictEqual(up.packageType('/res', { readFile: noFile }), null);
    assert.strictEqual(up.packageType(undefined, { readFile: fileSays('deb') }), null);
});

// ---------------------------------------------------------------------------
// Installing a downloaded update without asking (ADR-041)
// ---------------------------------------------------------------------------
const HOUR = 60 * 60 * 1000;
const due = (o) => up.idleInstallDue({ downloadedAt: 0, now: 25 * HOUR, idleSeconds: 31 * 60, busy: false, ...o });

test('an update waiting over 24 h installs once the computer has been idle 30 min', () => {
    assert.strictEqual(due({}), true);
});

test('it waits during the first 24 h: closing the app installs it sooner', () => {
    assert.strictEqual(due({ now: 23 * HOUR }), false);
    assert.strictEqual(due({ now: 24 * HOUR }), true);
});

test('it never restarts while someone is using the computer', () => {
    assert.strictEqual(due({ idleSeconds: 29 * 60 }), false);
    assert.strictEqual(due({ idleSeconds: 30 * 60 }), true);
});

test('it never restarts during a chat or a model download', () => {
    assert.strictEqual(due({ busy: true }), false);
});

test('no downloaded update, or unknown idle time, means no restart', () => {
    assert.strictEqual(due({ downloadedAt: null }), false);
    assert.strictEqual(due({ downloadedAt: undefined }), false);
    assert.strictEqual(due({ idleSeconds: NaN }), false);
    assert.strictEqual(due({ idleSeconds: undefined }), false);
});

test('the Launcher no longer interrupts with a "Restart Now / Later" dialog', () => {
    const src = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', 'main.js'), 'utf8');
    assert.doesNotMatch(src, /Restart Now/);
    assert.match(src, /autoInstallOnAppQuit = true/);
    assert.match(src, /idleInstallDue\(/);
});
