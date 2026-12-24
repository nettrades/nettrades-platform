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
// Installing (ADR-041): at the next quit or restart, never by itself
// ---------------------------------------------------------------------------
const fs = require('node:fs');
const HOUR = 60 * 60 * 1000;
const mainSrc = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');

test('the notice shows once a downloaded update has waited 24 h', () => {
    assert.strictEqual(up.noticeDue({ downloadedAt: 0, now: 23 * HOUR }), false);
    assert.strictEqual(up.noticeDue({ downloadedAt: 0, now: 24 * HOUR }), true);
    assert.strictEqual(up.noticeDue({ downloadedAt: 0, now: 100 * HOUR }), true);
});

test('no downloaded update, or an unknown time, means no notice', () => {
    for (const v of [null, undefined, NaN, '0']) assert.strictEqual(up.noticeDue({ downloadedAt: v, now: 25 * HOUR }), false);
    assert.strictEqual(up.noticeDue({ downloadedAt: 0, now: undefined }), false);
});

test('the Launcher never restarts into an update without the person', () => {
    // quitAndInstall is reached only through installUpdateNow ...
    assert.strictEqual((mainSrc.match(/autoUpdater\.quitAndInstall\(/g) || []).length, 1);
    const i = mainSrc.indexOf('function installUpdateNow(');
    const j = mainSrc.indexOf('\n}\n', i);
    assert.ok(mainSrc.indexOf('autoUpdater.quitAndInstall(') > i && mainSrc.indexOf('autoUpdater.quitAndInstall(') < j);
    // ... and installUpdateNow only from the "Restart now" handler.
    const calls = [...mainSrc.matchAll(/installUpdateNow\(/g)].map((m) => m.index).filter((k) => k !== i + 'function '.length);
    assert.strictEqual(calls.length, 1);
    const handler = mainSrc.lastIndexOf("registerSafe('install-update-now'", calls[0]);
    assert.ok(handler > 0 && calls[0] - handler < 600, 'called from install-update-now');
    // No timer installs: the old idle restart is gone.
    assert.doesNotMatch(mainSrc, /idleInstallDue|installUpdateIfIdle|getSystemIdleTime/);
    // It installs at the next quit; no "Restart Now / Later" dialog.
    assert.doesNotMatch(mainSrc, /Restart Now/);
    assert.match(mainSrc, /autoInstallOnAppQuit = true/);
});

test('Restart now waits for a running chat or model download', () => {
    const h = mainSrc.slice(mainSrc.indexOf("registerSafe('install-update-now'"));
    assert.match(h.slice(0, 500), /await nodeBusy\(\)[\s\S]*still running/);
});

test('the notice timer only sends the notice', () => {
    const f = mainSrc.slice(mainSrc.indexOf('function sendUpdateNoticeIfDue('));
    const body = f.slice(0, f.indexOf('\n}\n'));
    assert.match(body, /status: 'notice'/);
    assert.doesNotMatch(body, /install|quit/i);
    assert.match(mainSrc, /setInterval\(sendUpdateNoticeIfDue, updater\.NOTICE_CHECK_INTERVAL_MS\)/);
});

// ---------------------------------------------------------------------------
// Turning updates off: administrators only (ADR-041)
// ---------------------------------------------------------------------------
const rootDir = { uid: 0, mode: 0o40755, isFile: () => false };
const rootFile = { uid: 0, mode: 0o100644, isFile: () => true };
const policyWith = ({ file = rootFile, dir = rootDir, text = '{"autoUpdate": false}', platform = 'linux' } = {}) =>
    up.managedPolicy({
        platform,
        statSync: (p) => (p === up.POLICY_FILES[platform] ? file : dir),
        readFile: () => text,
    });

test('a root-owned policy file turns updates off, with its path as the reason', () => {
    assert.deepStrictEqual(policyWith(), { autoUpdate: false, source: '/etc/nettrades/launcher-policy.json' });
    assert.strictEqual(policyWith({ platform: 'darwin' }).autoUpdate, false);
});

test('a policy file a user could have written is ignored', () => {
    assert.strictEqual(policyWith({ file: { ...rootFile, uid: 1000 } }).autoUpdate, true);
    assert.strictEqual(policyWith({ file: { ...rootFile, mode: 0o100666 } }).autoUpdate, true);
    assert.strictEqual(policyWith({ file: { ...rootFile, mode: 0o100664 } }).autoUpdate, true);
    assert.strictEqual(policyWith({ dir: { ...rootDir, mode: 0o40777 } }).autoUpdate, true);
    assert.strictEqual(policyWith({ dir: { ...rootDir, uid: 1000 } }).autoUpdate, true);
    assert.strictEqual(policyWith({ file: { ...rootFile, isFile: () => false } }).autoUpdate, true);
});

test('a missing, unreadable or other policy keeps updates on', () => {
    assert.strictEqual(up.managedPolicy({ platform: 'linux', statSync: noFile }).autoUpdate, true);
    for (const text of ['not json', '{"autoUpdate": true}', '{"autoUpdate": "false"}', '{}', 'null']) {
        assert.strictEqual(policyWith({ text }).autoUpdate, true, text);
    }
    assert.strictEqual(up.managedPolicy({ platform: 'freebsd' }).autoUpdate, true);
});

test('Windows: the HKLM Policies value AutoUpdate = 0 turns updates off', () => {
    const reg = (out) => up.managedPolicy({ platform: 'win32', regQuery: () => out });
    assert.strictEqual(reg('\r\nHKEY_LOCAL_MACHINE\\SOFTWARE\\Policies\\NETTRADES\\Launcher\r\n    AutoUpdate    REG_DWORD    0x0\r\n').autoUpdate, false);
    assert.strictEqual(reg('    AutoUpdate    REG_DWORD    0x1\r\n').autoUpdate, true);
    assert.strictEqual(reg('    AutoUpdate    REG_SZ    0\r\n').autoUpdate, true);
    assert.strictEqual(up.managedPolicy({ platform: 'win32', regQuery: () => { throw new Error('not found'); } }).autoUpdate, true);
});

test('updateSupport obeys the managed policy and says who turned it off', () => {
    const r = up.updateSupport({ isPackaged: true, platform: 'win32', env: {}, policy: { autoUpdate: false, source: 'the policy' } });
    assert.deepStrictEqual(r, { enabled: false, reason: 'turned off by your administrator (the policy)' });
    assert.strictEqual(up.updateSupport({ isPackaged: true, platform: 'win32', env: {}, policy: { autoUpdate: true } }).enabled, true);
    assert.match(mainSrc, /policy: updater\.managedPolicy\(\{ platform: process\.platform \}\)/);
});

test('Settings shows the state, read-only: no switch a person can turn off', () => {
    const page = fs.readFileSync(path.join(__dirname, '..', 'page.js'), 'utf8');
    assert.doesNotMatch(page, /settings-auto-update/);
    assert.match(page, /id="settings-update-mode"/);
    assert.match(page, /Only an administrator can turn them off/);
    assert.match(fs.readFileSync(path.join(__dirname, '..', 'preload.js'), 'utf8'), /updateStateGet: \(\) => ipcRenderer\.invoke\('update-state-get'\)/);
});
