'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { appPageUrl, isAppPage, isTrustedSender } = require('../window-guard');

const APP = appPageUrl('/opt/NETTRADES Launcher/resources/app.asar/index.html');

test('the app page matches, with or without #fragment and ?query', () => {
    assert.ok(isAppPage(APP, APP, 'linux'));
    assert.ok(isAppPage(APP + '#models', APP, 'linux'));
    assert.ok(isAppPage(APP + '?x=1', APP, 'linux'));
    assert.ok(isAppPage('file:///opt/NETTRADES%20Launcher/resources/app.asar/index.html', APP, 'linux'));
});

test('Windows drive letter and path case do not refuse the real page', () => {
    const win = 'file:///C:/Program%20Files/NETTRADES/resources/app.asar/index.html';
    assert.ok(isAppPage('file:///c:/program files/nettrades/resources/app.asar/index.html', win, 'win32'));
    assert.ok(!isAppPage('file:///c:/program files/nettrades/resources/app.asar/index.html', win, 'linux'));
});

test('any other page is refused', () => {
    for (const u of ['http://127.0.0.1:47999/evil.html', 'https://example.com/', 'file:///tmp/evil.html',
        'file:///opt/NETTRADES Launcher/resources/app.asar/other.html', 'about:blank', 'data:text/html,x',
        'javascript:alert(1)', 'file://evilhost/opt/NETTRADES%20Launcher/resources/app.asar/index.html',
        '', null, undefined, 'file:///opt/%E0%A4%A']) {
        assert.ok(!isAppPage(u, APP, 'linux'), String(u));
    }
});

test('IPC is accepted only from the main frame of the app window on the app page', () => {
    const mainFrame = { url: APP + '#dashboard' };
    const wc = { mainFrame };
    assert.ok(isTrustedSender({ sender: wc, senderFrame: mainFrame }, wc, APP, 'linux'));
    assert.ok(!isTrustedSender({ sender: { mainFrame }, senderFrame: mainFrame }, wc, APP, 'linux'), 'other webContents');
    assert.ok(!isTrustedSender({ sender: wc, senderFrame: { url: APP } }, wc, APP, 'linux'), 'subframe');
    assert.ok(!isTrustedSender({ sender: wc, senderFrame: null }, wc, APP, 'linux'), 'destroyed frame');
    const navigated = { url: 'http://127.0.0.1:47999/evil.html' };
    const wc2 = { mainFrame: navigated };
    assert.ok(!isTrustedSender({ sender: wc2, senderFrame: navigated }, wc2, APP, 'linux'), 'navigated away');
    assert.ok(!isTrustedSender({ sender: wc, senderFrame: mainFrame }, null, APP, 'linux'), 'no window yet');
});

// main.js must wire the guard in: navigation lock, and a sender check in
// registerSafe and the window-* listeners.
test('main.js installs the navigation lock and checks every IPC sender', () => {
    const main = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
    for (const ev of ["'will-navigate'", "'will-redirect'", "'will-attach-webview'"]) {
        assert.ok(main.includes(`.on(${ev}`), `missing ${ev} guard`);
    }
    const reg = main.slice(main.indexOf('function registerSafe'), main.indexOf('function registerSafe') + 600);
    assert.match(reg, /isTrustedSender\(/, 'registerSafe must check the sender');
    for (const ch of ['window-minimize', 'window-maximize', 'window-close']) {
        const at = main.indexOf(`ipcMain.on('${ch}'`);
        assert.ok(at > 0, ch);
        assert.match(main.slice(at, at + 200), /isTrustedSender\(/, `${ch} must check the sender`);
    }
});
