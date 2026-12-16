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
    assert.deepStrictEqual(up.updateSupport({ isPackaged: true, platform: 'linux', env: { APPIMAGE: '/home/u/NETTRADES.AppImage' }, resourcesPath: '/res', readFile: noFile }), { enabled: true });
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
