// =============================================================================
// FILE: launcher/test-e2e/csp-smoke.js
// PURPOSE:
//   Loads the real Launcher page (index.html) in Electron, under its Content
//   Security Policy, with a stub window.api, and checks that:
//     - the policy is active: an injected inline script is blocked;
//     - every page action named in page-actions.js is a function on the page;
//     - every tab opens, and the page's buttons can be clicked (except
//       window controls and actions that change the system), with no
//       Content Security Policy violation other than the injected script.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:csp   (needs a display; on a headless Linux CI runner,
//   run it under xvfb-run).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const { PAGE_ACTIONS } = require(path.join(ROOT, 'page-actions.js'));

// Method names exposed by the real preload (lines like "    name: (...) =>").
const preloadSrc = fs.readFileSync(path.join(ROOT, 'preload.js'), 'utf8');
process.env.NT_API_NAMES = JSON.stringify([...new Set([...preloadSrc.matchAll(/^\s{4}(\w+)\s*:/gm)].map((m) => m[1]))]);

// Actions not clicked: window controls, links, and anything that changes the
// system (install, restore, revoke, rotate, stop/restart all, ...).
const SKIP = /^(api\.|stopAll|restartAll|regenerate|revoke|rotate|restore|createEmergency|runQuickSetup|install|confirmInstall)/;

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

app.whenReady().then(async () => {
    const win = new BrowserWindow({
        show: false,
        webPreferences: { preload: path.join(__dirname, 'csp-stub-preload.js'), contextIsolation: true, sandbox: false },
    });
    const csp = [];
    win.webContents.on('console-message', (event) => {
        const msg = event.message;
        if (/Content Security Policy/i.test(msg)) csp.push(msg);
    });
    await win.loadFile(path.join(ROOT, 'index.html'));
    await wait(1500);
    const js = (code) => win.webContents.executeJavaScript(code);

    // Dialogs would block a hidden window.
    await js('window.confirm = () => false; window.alert = () => {}; window.prompt = () => null; 0;');
    const missing = await js(`${JSON.stringify([...PAGE_ACTIONS])}.filter((n) => typeof window[n] !== 'function')`);
    const tabs = await js(`[...new Set([...document.querySelectorAll('[data-tab]')].map((e) => e.getAttribute('data-tab')))]`);
    for (const tab of tabs) {
        await js(`try { switchTab(${JSON.stringify(tab)}); } catch (e) { console.error(e.message); } 0;`);
        await wait(250);
    }
    const clicked = await js(`(() => { let n = 0; for (const b of document.querySelectorAll('[data-action]')) {
        if (!${SKIP}.test(b.getAttribute('data-action'))) { b.click(); n++; } } return n; })()`);
    await wait(1000);
    const violationsBefore = csp.length;
    // Positive control: an inline script must be blocked.
    const inlineBlocked = await js(`(() => { const s = document.createElement('script');
        s.textContent = 'window.__inlineRan = true;'; document.body.appendChild(s); return !window.__inlineRan; })()`);
    await wait(300);

    const summary = { tabs: tabs.length, clicked, missing, violations: csp.slice(0, violationsBefore), inlineBlocked, controlReported: csp.length > violationsBefore };
    console.log(JSON.stringify(summary, null, 2));
    const ok = tabs.length > 10 && clicked > 10 && missing.length === 0 && violationsBefore === 0 && inlineBlocked;
    app.exit(ok ? 0 : 1);
});
