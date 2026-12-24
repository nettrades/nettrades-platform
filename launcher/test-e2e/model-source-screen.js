// =============================================================================
// FILE: launcher/test-e2e/model-source-screen.js
// PURPOSE:
//   Loads the real Launcher page (index.html) in Electron, once for each
//   model source the organisation can set (#310), with a stub window.api,
//   opens Models, and checks that:
//     - cache only: the catalogue has no download button, says "Set by your
//       organisation", and the note names the model cache;
//     - catalogue: the catalogue download button is there, with no note;
//     - the Mode panel says where models may come from.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:model-source  (needs a display; on a headless Linux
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

async function screen(source) {
    process.env.NT_MODEL_SOURCE = source;
    const win = new BrowserWindow({
        show: false,
        webPreferences: { preload: path.join(__dirname, 'model-source-stub-preload.js'), contextIsolation: true, sandbox: false },
    });
    await win.loadFile(path.join(ROOT, 'index.html'));
    await wait(1200);
    const js = (code) => win.webContents.executeJavaScript(code);
    await js('window.confirm = () => false; window.alert = () => {}; 0;');
    await js(`(() => { const n = document.querySelector('.nav-item[data-tab="models"]'); n && n.click(); 0; })()`);
    await wait(1200);
    const seen = await js(`({
        buttons: document.querySelectorAll('#node-catalog-body .catalog-download').length,
        off: [...document.querySelectorAll('#node-catalog-body .catalog-source-off')].map((x) => x.textContent),
        note: (() => { const n = document.getElementById('node-catalog-source-note'); return n && n.style.display !== 'none' ? n.textContent : ''; })(),
        panel: (document.getElementById('node-policy-model-source') || {}).textContent || '',
    })`);
    win.destroy();
    return seen;
}

// Any error (a page that fails to load, a script that throws) fails the test.
process.on('unhandledRejection', (e) => { console.error(e); app.exit(1); });
// Each screen gets its own window; closing one must not quit the app
// before the next is open.
app.on('window-all-closed', () => {});
app.whenReady().then(async () => {
    const cache = await screen('cache');
    const catalogue = await screen('catalogue');
    console.log(JSON.stringify({ cache, catalogue }, null, 2));
    const ok = cache.buttons === 0 && cache.off.length === 1 && cache.off[0] === 'Set by your organisation'
        && /model cache/.test(cache.note) && /model cache/.test(cache.panel)
        && catalogue.buttons === 1 && catalogue.off.length === 0 && catalogue.note === ''
        && /NETTRADES catalogue/.test(catalogue.panel);
    app.exit(ok ? 0 : 1);
});
