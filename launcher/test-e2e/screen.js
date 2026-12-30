// =============================================================================
// FILE: launcher/test-e2e/screen.js
// PURPOSE:
//   What the screen tests share. Each one opens the real Launcher page
//   (index.html, under its Content Security Policy) in Electron, with a
//   preload that stands in for the main process, and looks at what the page
//   shows:
//
//     const { app, open, finish } = require('./screen');
//     app.whenReady().then(async () => {
//         const page = await open('tokens-stub-preload.js');
//         await page.js("switchTab('tokens'); 0;");
//         await page.until('the tokens are listed', "!!document.querySelector('.token-table')");
//         finish({ ok: true });
//     });
//
//   visit(url) opens a page of a web server the same way, as a browser does:
//   web-pages.js and web-chat.js look at the Coordinator's pages with it.
//
//   A screen test never waits a fixed time for something to appear. It waits
//   until it is there (until), so it gives the same result on a slow or busy
//   computer; what never comes fails the test, which then says what was
//   missing.
//
//   Run one with its npm script (package.json, "test:..."), on a computer
//   with a display. test/screens.test.js runs them all on a virtual display.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, BrowserWindow, protocol } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const pageProtocol = require('../page-protocol');

const { PAGE_URL } = pageProtocol;
const PATIENCE_MS = 20_000; // how long until() waits for something that should take well under a second
const LIMIT_MS = 90_000; // for a whole test, which takes a few seconds

// The names of the methods the real preload has (lines like
// "    name: (...) =>"), so a stand-in has them all.
const preload = fs.readFileSync(path.join(ROOT, 'preload.js'), 'utf8');
process.env.NT_API_NAMES = JSON.stringify([...new Set([...preload.matchAll(/^\s{4}(\w+)\s*:/gm)].map((m) => m[1]))]);

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// The page comes from its own address, as in main.js.
pageProtocol.register(protocol);
app.whenReady().then(() => pageProtocol.serve(protocol));

// Any error fails the test: a page that does not load, a script that throws,
// and anything that never ends.
process.on('unhandledRejection', (e) => { console.error(e); app.exit(1); });
setTimeout(() => { console.error(`the test did not end within ${LIMIT_MS / 1000} s`); app.exit(1); }, LIMIT_MS);
// A test may open one window after another: closing one must not end it.
app.on('window-all-closed', () => {});

/** A window that shows a page, and the ways to look at it. */
async function look(webPreferences, prepare, load) {
    const win = new BrowserWindow({ show: false, width: 1280, height: 840, webPreferences }); // the size that main/window.js opens
    const violations = [];
    win.webContents.on('console-message', (event) => {
        if (/Content Security Policy/i.test(event.message)) violations.push(event.message);
    });
    await prepare(win);
    await load(win);
    // Electron only says that a script failed: say which one.
    const js = (code) => win.webContents.executeJavaScript(code).catch((e) => { throw new Error(`${e.message}\n${code.slice(0, 600)}`); });
    const until = async (what, code) => {
        for (const end = Date.now() + PATIENCE_MS; Date.now() < end; await wait(25)) {
            if (await js(`!!(${code})`)) return;
        }
        throw new Error(`the page never showed this: ${what}`);
    };
    // A dialog would wait for a person.
    await js('window.confirm = () => false; window.alert = () => {}; window.prompt = () => null; 0;');
    return {
        win, js, until, violations,
        /** A click by a person: some things, such as the clipboard, need one. */
        click: (what) => win.webContents.executeJavaScript(`${what}.click(); 0;`, true),
    };
}

/**
 * Opens the page with a stand-in for the main process. prepare(win) can set
 * the window up before the page loads; args are words for the stand-in, which
 * finds them in process.argv.
 */
async function open(preloadFile, { prepare = () => {}, args = [] } = {}) {
    const page = await look({ preload: path.join(__dirname, preloadFile), contextIsolation: true, sandbox: false, additionalArguments: args },
        prepare, (win) => win.loadURL(PAGE_URL));
    // The page asks the main process a few things first, and then opens the
    // screen it starts on: the chat, or Home when all screens are shown.
    await page.until('its first screen', "document.querySelector('.tab-content.active')?.children.length");
    return page;
}

/**
 * Opens a page of a web server, with nothing a browser doesn't have. What the
 * pages store is kept from one to the next, and gone when the test ends.
 */
const visit = (url, { prepare = () => {} } = {}) => look({ partition: 'visit', contextIsolation: true, sandbox: true },
    prepare, (win) => win.loadURL(url));

/** Ends the test: every check must be true. */
function finish(checks, more = {}) {
    const ok = Object.values(checks).every((c) => c === true);
    console.log(JSON.stringify({ ok, checks, ...more }, null, 2));
    app.exit(ok ? 0 : 1);
}

module.exports = { app, open, visit, finish, wait, ROOT, PAGE_URL };
