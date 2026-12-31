// =============================================================================
// FILE: launcher/test/update-majors.test.js
// PURPOSE:
//   Patches of the installed major version go on beside a new one (#629), and
//   an organisation's rule for updates is followed (#321):
//   main/updates.js with stand-ins for electron-updater and for GitHub's list
//   of releases. Nothing goes to the internet.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const Module = require('node:module');
const { EventEmitter } = require('node:events');

const UPDATES = path.join(__dirname, '..', 'main', 'updates.js');
process.resourcesPath = process.resourcesPath || __dirname; // Electron sets it
globalThis.setInterval = () => 1; // the hours between two looks
const settled = async () => { for (let i = 0; i < 20; i++) await new Promise(setImmediate); };
const RELEASES = ['v1.4.0', 'v1.5.0', 'v1.10.0', 'v2.0.0'].map((tag_name) => ({ tag_name }))
    .concat({ tag_name: 'v1.11.0', draft: true }, { tag_name: 'v1.12.0', prerelease: true });

/** A Launcher with this version. latest: what GitHub marks as the latest. */
function launcher({ current = '1.4.0', latest = '2.0.0', releases = RELEASES, listStatus = 200, config = {}, policy = null, releaseDate } = {}) {
    const it = { policy, latest, downloads: [], lists: 0, feeds: [], errors: [], sent: [], config: { ...config }, handlers: {} };
    const up = Object.assign(new EventEmitter(), {
        setFeedURL(feed) { it.feeds.push(feed); },
        async checkForUpdates() {
            up.emit('checking-for-update');
            const feed = it.feeds.at(-1);
            const version = feed.provider === 'github' ? it.latest : feed.url.split('/v').at(-1);
            up.emit(version === current ? 'update-not-available' : 'update-available', { version, releaseDate });
        },
        // As in electron-updater: while one is on its way, no other begins.
        async downloadUpdate() { if (!it.coming) { it.coming = it.state().then((s) => s.version); it.downloads.push(await it.coming); } },
    });
    it.arrives = async () => { const version = await it.coming; it.coming = null; up.emit('update-downloaded', { version }); await settled(); };
    const stands = {
        electron: { app: { isPackaged: true, getVersion: () => current }, powerMonitor: { getSystemIdleTime: () => 0 },
            net: { fetch: async () => { it.lists++; return { ok: listStatus === 200, status: listStatus, json: async () => releases }; } } },
        'electron-updater': { autoUpdater: up },
        '../update-signature': { checkDownloadedUpdate: async () => ({ ok: true }) },
        './context': { registerSafe: (name, f) => { it.handlers[name] = f; }, logInfo() {}, logError: (m) => it.errors.push(m), send: (_channel, data) => it.sent.push(data) },
        './config': { readConfig: () => it.config, changeConfig: (c) => Object.assign(it.config, c) },
        './node': { stopForGood: async () => {}, nodeBusy: async () => false, nodeCall: async () => it.policy || { success: false } },
        './deploy': { deployRunning: () => false },
        '../updater': { ...require('../updater'), updateSupport: () => ({ enabled: true }) },
    };
    const load = Module._load;
    Module._load = (name, ...rest) => stands[name] || load(name, ...rest);
    try {
        delete require.cache[UPDATES];
        const main = require(UPDATES);
        main.setupAutoUpdater();
        it.look = async () => { main.checkForUpdatesSafe(); await settled(); };
    } finally { Module._load = load; }
    it.state = () => it.handlers['update-state-get']();
    it.approve = async (version) => { const r = await it.handlers['update-approve'](null, version); await settled(); return r; };
    return it;
}

test('the newest patch comes by itself, and the new major version is offered beside it', async () => {
    const it = launcher();
    await it.look();
    assert.deepStrictEqual(it.downloads, ['1.10.0']);
    assert.strictEqual((await it.state()).next, '2.0.0');
    await it.arrives();
    const { status, version, next } = await it.state();
    assert.deepStrictEqual({ status, version, next }, { status: 'downloaded', version: '1.10.0', next: '2.0.0' });
    // The next look finds nothing new: what is ready stays ready.
    await it.look();
    const later = await it.state();
    assert.deepStrictEqual([later.status, later.version, later.next], ['downloaded', '1.10.0', '2.0.0']);
    assert.deepStrictEqual(it.downloads, ['1.10.0']);
    assert.strictEqual(it.sent.filter((x) => x.tell).length, 1, 'they are told once');
    assert.deepStrictEqual(it.errors, []);
});

test('who said yes to version 2 gets it, and the list isn\'t asked for', async () => {
    const it = launcher({ config: { approvedMajor: 2 } });
    await it.look();
    assert.deepStrictEqual([it.downloads, it.lists, (await it.state()).next], [['2.0.0'], 0, null]);
});

test('with the newest patch nothing is downloaded, and version 2 is still offered', async () => {
    const it = launcher({ current: '1.10.0' });
    await it.look();
    const { status, next } = await it.state();
    assert.deepStrictEqual([it.downloads, status, next], [[], 'waiting', '2.0.0']);
});

test('without the list version 2 is still offered; only the log says what went wrong', async () => {
    const it = launcher({ listStatus: 403 });
    await it.look();
    const { status, next, error } = await it.state();
    assert.deepStrictEqual([it.downloads, status, next, error], [[], 'waiting', '2.0.0', null]);
    assert.match(it.errors.join(), /HTTP 403/);
    assert.ok(!it.sent.some((x) => x.status === 'error'));
});

test('the list is asked for only when the latest release is a new major version', async () => {
    const it = launcher({ latest: '1.10.0' });
    await it.look();
    assert.deepStrictEqual([it.downloads, it.lists], [['1.10.0'], 0]);
});

test('a yes while a patch is on its way: version 2 comes after it', async () => {
    const it = launcher();
    await it.look();
    assert.strictEqual((await it.approve('2.0.0')).success, true);
    assert.deepStrictEqual(it.downloads, ['1.10.0']);
    await it.arrives();
    assert.deepStrictEqual(it.downloads, ['1.10.0', '2.0.0']);
    await it.arrives();
    assert.deepStrictEqual([(await it.state()).version, it.downloads.length], ['2.0.0', 2]);
});

test('only the version that is offered can be chosen, and one that is withdrawn isn\'t offered any more', async () => {
    const it = launcher();
    for (const version of ['2.0.0', undefined]) assert.strictEqual((await it.approve(version)).success, false, 'before it was found');
    await it.look();
    for (const version of ['3.0.0', '1.10.0', null]) assert.strictEqual((await it.approve(version)).success, false, String(version));
    it.latest = '1.10.0';
    await it.look();
    assert.strictEqual((await it.state()).next, null);
    assert.strictEqual((await it.approve('2.0.0')).success, false);
    assert.strictEqual(it.config.approvedMajor, undefined);
});

// ─── The rule of an organisation (#321) ───
const ruled = (updates) => ({ success: true, data: { enrolled: true, organisation: { updates } } });
const daysAgo = (n) => new Date(Date.now() - n * 24 * 3600 * 1000).toISOString();

test('where the organisation stops updates, nothing is asked for on the internet', async () => {
    const it = launcher({ latest: '1.5.0', policy: ruled({ by_themselves: false, wait_days: 0 }) });
    await it.look();
    assert.deepStrictEqual([it.feeds, it.downloads, (await it.state()).status], [[], [], 'stopped']);
    const asked = await it.handlers['check-for-update']();
    assert.match(asked.error, /organisation has stopped updates/);
    // With the next look after the administrator allows it again, it comes.
    it.policy = ruled({ by_themselves: true, wait_days: 0 });
    assert.deepStrictEqual(await it.handlers['check-for-update'](), { success: true });
    await settled();
    assert.deepStrictEqual(it.downloads, ['1.5.0']);
});

test('a version waits as many days as the organisation chose, and then comes', async () => {
    const policy = ruled({ by_themselves: true, wait_days: 7 });
    const early = launcher({ latest: '1.5.0', policy, releaseDate: daysAgo(6) });
    await early.look();
    const { status, version, until } = await early.state();
    assert.deepStrictEqual([early.downloads, status, version], [[], 'later', '1.5.0']);
    assert.ok(until > Date.now() && until < Date.now() + 25 * 3600 * 1000);
    const later = launcher({ latest: '1.5.0', policy, releaseDate: daysAgo(8) });
    await later.look();
    assert.deepStrictEqual(later.downloads, ['1.5.0']);
});

test('while the NODE doesn\'t answer, the last rule counts; after leaving, none', async () => {
    const it = launcher({ latest: '1.5.0', policy: ruled({ by_themselves: false, wait_days: 0 }) });
    await it.look();
    it.policy = null;
    await it.look();
    assert.deepStrictEqual(it.downloads, []);
    it.policy = { success: true, data: { enrolled: false } };
    await it.look();
    assert.deepStrictEqual([it.downloads, it.config.organisationUpdates], [['1.5.0'], null]);
});

test('a new major version comes when the organisation\'s Coordinator has it, and nobody here is asked', async () => {
    const it = launcher({ policy: ruled({ by_themselves: true, wait_days: 0, major: 1 }) });
    await it.look();
    assert.deepStrictEqual([it.downloads, (await it.state()).next], [['1.10.0'], '2.0.0']);
    assert.ok(!it.sent.some((x) => x.tell), 'no message: there is nothing to decide');
    assert.match((await it.approve('2.0.0')).error, /after its Coordinator has it/);
    await it.arrives();
    it.policy = ruled({ by_themselves: true, wait_days: 0, major: 2 });
    await it.look();
    assert.deepStrictEqual([it.downloads, (await it.state()).next], [['1.10.0', '2.0.0'], null]);
});

test('who said yes before they joined waits for the Coordinator too, and still gets the patches', async () => {
    const it = launcher({ policy: ruled({ by_themselves: true, wait_days: 0, major: 1 }), config: { approvedMajor: 2 } });
    await it.look();
    assert.deepStrictEqual(it.downloads, ['1.10.0']);
});

test('while the Coordinator\'s version isn\'t known the person is asked, as on their own computer', async () => {
    const it = launcher({ policy: ruled({ by_themselves: true, wait_days: 0, major: 0 }) });
    await it.look();
    assert.strictEqual(it.sent.filter((x) => x.tell).length, 1);
    assert.strictEqual((await it.approve('2.0.0')).success, true);
});
