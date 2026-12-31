'use strict';
const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const up = require('../updater');
const { part } = require('./page-source');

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
const mainSrc = require('./page-source').mainSource();

test('the notice shows once a downloaded update has waited 24 h', () => {
    assert.strictEqual(up.noticeDue({ downloadedAt: 0, now: 23 * HOUR }), false);
    assert.strictEqual(up.noticeDue({ downloadedAt: 0, now: 24 * HOUR }), true);
    assert.strictEqual(up.noticeDue({ downloadedAt: 0, now: 100 * HOUR }), true);
});

test('no downloaded update, or an unknown time, means no notice', () => {
    for (const v of [null, undefined, NaN, '0']) assert.strictEqual(up.noticeDue({ downloadedAt: v, now: 25 * HOUR }), false);
    assert.strictEqual(up.noticeDue({ downloadedAt: 0, now: undefined }), false);
});

test('the Launcher restarts into an update only when the person said so', () => {
    // quitAndInstall is reached only through installUpdateNow ...
    assert.strictEqual((mainSrc.match(/autoUpdater\.quitAndInstall\(/g) || []).length, 1);
    assert.match(part(mainSrc, 'function installUpdateNow('), /autoUpdater\.quitAndInstall\(/);
    // ... and that only from "Restart now" and from the hours that the person
    // chose, which ask what restartDue says and whether something is running.
    const calls = [...mainSrc.matchAll(/(?<!function )installUpdateNow\(([^)]*)\)/g)].map((m) => m[1]).sort();
    assert.deepStrictEqual(calls, ["'the hours that the person chose'", "'the user chose Restart now'"]);
    assert.match(part(mainSrc, "registerSafe('install-update-now'"), /if \(await nodeBusy\(\)\) \{\s*return \{ success: false/);
    assert.match(part(mainSrc, 'async function installAtNight('), /const due = updater\.restartDue\(\{ plan: readPlan\(\), [^\n]*\n    if \(due && !deployRunning\(\) && !\(await nodeBusy\(\)\)\) installUpdateNow\(/);
    // It installs at the next quit; no "Restart Now / Later" dialog.
    assert.doesNotMatch(mainSrc, /Restart Now/);
    assert.match(mainSrc, /autoInstallOnAppQuit = true/);
});

test('the hours for a restart: off until chosen, also over midnight, and only while nobody uses the computer', () => {
    const { restartDue, planOf, validPlan, IDLE_SECONDS } = up;
    const at = (hour, minute = 0) => new Date(2026, 11, 26, hour, minute);
    const base = { plan: { restart: true, from: 2, to: 5 }, downloadedAt: 1, idleSeconds: IDLE_SECONDS };
    const due = (now, change = {}) => restartDue({ ...base, now, ...change });
    assert.deepStrictEqual([1, 2, 4, 5, 14].map((x) => due(at(x))), [false, true, true, false, false]);
    assert.strictEqual(due(at(4, 59)), true);
    const night = { plan: { restart: true, from: 22, to: 3 } };
    assert.deepStrictEqual([21, 22, 0, 2, 3, 12].map((x) => due(at(x), night)), [false, true, true, true, false, false]);
    assert.strictEqual(due(at(3), { idleSeconds: IDLE_SECONDS - 1 }), false, 'somebody uses it');
    assert.strictEqual(due(at(3), { downloadedAt: null }), false, 'nothing to install');
    assert.strictEqual(due(at(3), { plan: { restart: false, from: 2, to: 5 } }), false, 'not chosen');
    // What is missing or not right reads as off.
    for (const bad of [undefined, null, {}, { restart: 'yes', from: 2, to: 5 }, { restart: true, from: 2, to: 2 }, { restart: true, from: -1, to: 5 }, { restart: true, from: 2, to: 24 }, { restart: true, from: 2.5, to: 5 }]) {
        assert.strictEqual(validPlan(bad), false, JSON.stringify(bad));
        assert.deepStrictEqual(planOf(bad), { restart: false, from: 2, to: 5 });
    }
    assert.deepStrictEqual(planOf({ restart: true, from: 1, to: 4, other: 'x' }), { restart: true, from: 1, to: 4 });
});

test('Restart now waits for a running chat or model download', () => {
    const h = mainSrc.slice(mainSrc.indexOf("registerSafe('install-update-now'"));
    assert.match(h.slice(0, 500), /await nodeBusy\(\)[\s\S]*still running/);
});

test('a person is asked before a new major version, and only then (#602)', () => {
    const ask = (version, approved, current = '1.4.0') => up.askFirst({ current, version, approved });
    assert.deepStrictEqual(['1.4.1', '1.5.0', '1.99.0'].map((v) => ask(v)), [false, false, false]);
    assert.strictEqual(ask('2.0.0'), true);
    assert.strictEqual(ask('2.0.0', 2), false, 'they said yes');
    assert.strictEqual(ask('2.1.0', 2), false, 'and it was for version 2');
    assert.strictEqual(ask('3.0.0', 2), true, 'not for version 3');
    assert.strictEqual(ask('1.0.0', undefined, '0.9.0'), true);
    assert.strictEqual(ask('new'), true, 'a version that is not one is not taken without a word');
    // Nothing is downloaded before that decision, and only what waits can be approved.
    assert.match(mainSrc, /autoUpdater\.autoDownload = false;/);
    assert.strictEqual(mainSrc.match(/autoUpdater\.downloadUpdate\(\)/g).length, 1);
    const found = mainSrc.slice(mainSrc.indexOf("autoUpdater.on('update-available'"));
    assert.match(found.slice(0, found.indexOf('\n    });')), /askFirst\([\s\S]*return;[\s\S]*download\(version\)/);
    assert.match(mainSrc.slice(mainSrc.indexOf("registerSafe('update-approve'")).slice(0, 500), /version !== updateState\.next/);
    assert.doesNotMatch(mainSrc.slice(mainSrc.indexOf("registerSafe('update-approve'")).slice(0, 500), /status !== 'waiting'/);
});

test('the newest release of the installed major excludes drafts, pre-releases and malformed tags', () => {
    const releases = [
        { tag_name: 'v1.4.0' },
        { tag_name: 'v1.5.0' },
        { tag_name: 'v1.10.0' },
        { tag_name: 'v2.0.0' },
        { tag_name: 'v1.11.0', draft: true },
        { tag_name: 'v1.12.0', prerelease: true },
        { tag_name: 'not-a-version' },
        { tag_name: '1.13.0' },
    ];
    assert.strictEqual(up.newestOf(releases, '1.4.0'), '1.10.0');
    assert.strictEqual(up.newestOf(releases, '1.10.0'), null);
    assert.strictEqual(up.newestOf(null, '1.4.0'), null);
    assert.strictEqual(up.newestOf(releases, 'v1.4.0'), null);
    assert.strictEqual(up.askFirst({ current: '1.4.0', version: '2.0.0', approved: 2 }), false);
});

test('the release list uses the public endpoint and reports HTTP or response errors', async () => {
    let request;
    const releases = await up.releaseList(async (url, options) => {
        request = { url, options };
        return { ok: true, json: async () => [{ tag_name: 'v1.5.0' }] };
    });
    assert.strictEqual(request.url, up.RELEASES_API);
    assert.deepStrictEqual(releases, [{ tag_name: 'v1.5.0' }]);
    await assert.rejects(up.releaseList(async () => ({ ok: false, status: 403 })), /HTTP 403/);
    await assert.rejects(up.releaseList(async () => ({ ok: true, json: async () => ({}) })), /invalid list/);
});

test('the notice timer only sends the notice', () => {
    const f = mainSrc.slice(mainSrc.indexOf('function sendUpdateNoticeIfDue('));
    const body = f.slice(0, f.indexOf('\n}\n'));
    assert.match(body, /status: 'notice'/);
    assert.doesNotMatch(body, /install|quit/i);
    assert.match(mainSrc, /setInterval\(\(\) => \{\s*sendUpdateNoticeIfDue\(\);\s*installAtNight\(\)\.catch\([^\n]*\n\s*\}, updater\.NOTICE_CHECK_INTERVAL_MS\)/);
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

test('Settings shows the state, and no switch that turns updates off', () => {
    const { pageSource, offers } = require('./page-source');
    const screen = part(fs.readFileSync(path.join(__dirname, '..', 'page', 'settings.js'), 'utf8'), "views.updates = page('Updates'");
    assert.deepStrictEqual([...screen.matchAll(/toggle\('([^']+)'/g)].map((m) => m[1]), ['Restart by itself at night']);
    assert.match(pageSource(), /Only an administrator can turn them off/);
    assert.ok(offers('updateStateGet', 'update-state-get'));
    // What the page may change is when it restarts, never whether it looks.
    assert.doesNotMatch(mainSrc, /registerSafe\('update-[a-z-]*(off|disable|enable)/);
});

test('a copy that no installer made does not look for updates, and says why', () => {
    const r = up.updateSupport({ isPackaged: true, platform: 'win32', env: {}, resourcesPath: 'C:\\res', readFile: noFile, hasFeed: false });
    assert.strictEqual(r.enabled, false);
    assert.match(r.reason, /not made by an installer/);
});

test('why an update failed is one plain sentence', () => {
    assert.match(up.plainError('net::ERR_INTERNET_DISCONNECTED'), /could not be reached/);
    assert.match(up.plainError('getaddrinfo ENOTFOUND github.com'), /could not be reached/);
    assert.match(up.plainError('HttpError: 404 "method: GET url: https://…"\nHeaders: {…}'), /no new version/);
    assert.strictEqual(up.plainError('sha512 checksum mismatch\n    at x.js:1'), 'sha512 checksum mismatch');
    assert.strictEqual(up.plainError(`${'a'.repeat(300)}`).length, 160);
    assert.strictEqual(up.plainError(undefined), 'unknown error');
});

test('the rule of an organisation is read strictly, and an older Coordinator has none', () => {
    const { organisationRule, heldUntil } = require('../updater');
    const of = (updates) => organisationRule({ success: true, data: { enrolled: true, organisation: { updates } } });
    assert.equal(of(undefined), null);
    assert.deepEqual(of({ by_themselves: 'yes', wait_days: '7' }), { by_themselves: false, wait_days: 0, major: 0 });
    assert.deepEqual(of({ by_themselves: true, wait_days: 400, major: 2 }), { by_themselves: true, wait_days: 30, major: 2 });
    const last = { by_themselves: true, wait_days: 3 };
    for (const none of [null, {}, { success: false }]) assert.equal(organisationRule(none, last), last);
    assert.equal(heldUntil({ rule: last, releaseDate: undefined, now: 0 }), null);
    assert.equal(heldUntil({ rule: null, releaseDate: '2027-01-01T00:00:00Z', now: 0 }), null);
    const out = Date.parse('2027-01-01T00:00:00Z');
    assert.equal(heldUntil({ rule: last, releaseDate: '2027-01-01T00:00:00Z', now: out }), out + 3 * 24 * 3600 * 1000);
    assert.equal(heldUntil({ rule: last, releaseDate: '2027-01-01T00:00:00Z', now: out + 3 * 24 * 3600 * 1000 }), null);
});
