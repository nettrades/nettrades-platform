// =============================================================================
// FILE: launcher/test-e2e/update-notice.js
// PURPOSE:
//   Loads the real Launcher page (index.html) in Electron with a stub
//   window.api that reports an update downloaded over 24 hours ago (#321,
//   ADR-041), and checks that:
//     - the non-blocking "Restart to finish the update" notice shows;
//     - nothing restarts until "Restart now" is clicked, and that click
//       asks once;
//     - Settings shows that updates are on, the version and the update
//       ready, with a Restart now button and no switch to turn them off.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:update-notice  (needs a display; on a headless Linux
//   CI runner, run it under xvfb-run).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const preloadSrc = fs.readFileSync(path.join(ROOT, 'preload.js'), 'utf8');
process.env.NT_API_NAMES = JSON.stringify([...new Set([...preloadSrc.matchAll(/^\s{4}(\w+)\s*:/gm)].map((m) => m[1]))]);

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

app.whenReady().then(async () => {
    const win = new BrowserWindow({
        show: false,
        webPreferences: { preload: path.join(__dirname, 'update-stub-preload.js'), contextIsolation: true, sandbox: false },
    });
    await win.loadFile(path.join(ROOT, 'index.html'));
    await wait(1500);
    const js = (code) => win.webContents.executeJavaScript(code);
    await js('window.confirm = () => false; window.alert = () => {}; 0;');

    const banner = await js(`(() => { const b = document.getElementById('update-banner');
        return b ? { text: b.textContent, role: b.getAttribute('role') } : null; })()`);
    await wait(500);
    const restartsBefore = await js('window.api.testRestarts()');
    await js(`(() => { const b = [...document.querySelectorAll('#update-banner button')].find((x) => x.textContent === 'Restart now'); b && b.click(); 0; })()`);
    await wait(300);
    const restartsAfter = await js('window.api.testRestarts()');

    await js(`(() => { const n = document.querySelector('.nav-item[data-tab="settings"]'); n && n.click(); 0; })()`);
    await wait(600);
    const settings = await js(`({
        mode: (document.getElementById('settings-update-mode') || {}).textContent || '',
        state: (document.getElementById('settings-update-state') || {}).textContent || '',
        restartShown: (() => { const b = document.getElementById('settings-update-restart'); return !!b && b.style.display !== 'none'; })(),
        offSwitch: !!document.getElementById('settings-auto-update'),
    })`);

    const summary = { banner, restartsBefore, restartsAfter, settings };
    console.log(JSON.stringify(summary, null, 2));
    const ok = !!banner && /Restart to finish the update to NETTRADES 9\.9\.9/.test(banner.text) && banner.role === 'status'
        && restartsBefore === 0 && restartsAfter === 1
        && /Automatic updates are on\. This is version 1\.0\.0/.test(settings.mode)
        && /Version 9\.9\.9 is ready/.test(settings.state)
        && settings.restartShown && !settings.offSwitch;
    app.exit(ok ? 0 : 1);
});
