// =============================================================================
// FILE: launcher/test-e2e/tokens-tab.js
// PURPOSE:
//   The Tokens tab (#337) in the real Launcher page, under its Content
//   Security Policy, with fakes for the main process (tokens-stub-preload.js).
//   It checks that:
//     - the open tokens are listed, and "Show used, expired and revoked"
//       asks for every one;
//     - a new token is made with the chosen role and expiry, shown once with
//       the Coordinator's fingerprint, and saved to a file by its id only;
//     - closing the window forgets the token in the main process;
//     - an open token is revoked by its id;
//     - no call from the page carries the token, and there is no Content
//       Security Policy violation.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:tokens   (needs a display; under xvfb-run on CI).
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
const TOKEN = `nte2.Abcdefghijklmnopqrstuvwxyz0123456789_-ABCDE.${'M'.repeat(400)}`;
const PIN = `sha256:${'ab'.repeat(32)}`;
process.env.NT_TEST_JOIN_TOKEN = TOKEN;
process.env.NT_TEST_PIN = PIN;

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
process.on('unhandledRejection', (e) => { console.error(e); app.exit(1); });

app.whenReady().then(async () => {
    const win = new BrowserWindow({
        show: false,
        webPreferences: { preload: path.join(__dirname, 'tokens-stub-preload.js'), contextIsolation: true, sandbox: false },
    });
    const csp = [];
    win.webContents.on('console-message', (event) => {
        if (/Content Security Policy/i.test(event.message)) csp.push(event.message);
    });
    await win.loadFile(path.join(ROOT, 'index.html'));
    await wait(1500);
    const js = (code) => win.webContents.executeJavaScript(code);
    const checks = {};

    await js("window.confirm = () => true; window.alert = () => {}; switchTab('tokens'); 0;");
    await wait(500);
    checks.listsOpenTokens = await js(`(() => {
        const rows = [...document.querySelectorAll('#tokens-content .token-table tbody tr')];
        return rows.length === 1 && rows[0].textContent.includes('GPU worker') && rows[0].textContent.includes('open')
            && !!rows[0].querySelector('.btn-revoke-token');
    })()`);

    await js("document.getElementById('tokens-show-closed').click(); 0;");
    await wait(300);
    checks.showsClosedTokens = await js(`(() => {
        const rows = [...document.querySelectorAll('#tokens-content .token-table tbody tr')];
        return rows.length === 2 && rows[1].textContent.includes('nd-0123456789abcdef')
            && !rows[1].querySelector('.btn-revoke-token');
    })()`);

    await js("document.getElementById('btn-create-token').click(); 0;");
    await wait(200);
    await js("document.getElementById('token-ttl').value = '3600'; document.getElementById('btn-token-submit').click(); 0;");
    await wait(400);
    checks.showsTheTokenOnce = await js(`(() => {
        const box = document.getElementById('token-plaintext');
        return !!box && box.textContent === ${JSON.stringify(TOKEN)}
            && document.querySelector('.token-pin').textContent.includes(${JSON.stringify(PIN)})
            && document.getElementById('btn-token-submit').disabled === true;
    })()`);
    await js("document.getElementById('btn-save-token').click(); 0;");
    await wait(200);
    await js("closeModal(); 0;");
    await wait(200);
    checks.tokenGoneFromThePage = await js(`!document.documentElement.outerHTML.includes(${JSON.stringify(TOKEN.slice(5, 40))})`);

    await js("document.querySelector('#tokens-content .btn-revoke-token').click(); 0;");
    await wait(300);

    const calls = await js('window.__tokenCalls()');
    const byName = (n) => calls.filter((c) => c.name === n).map((c) => c.args);
    checks.createdWithTheChoices = JSON.stringify(byName('createToken')) === JSON.stringify([[{ role: 'rpc_worker', ttlSeconds: 3600 }]]);
    checks.savedByIdOnly = JSON.stringify(byName('saveEnrolmentToken')) === JSON.stringify([[7]]);
    checks.forgottenOnClose = JSON.stringify(byName('forgetEnrolmentToken')) === JSON.stringify([[7]]);
    checks.revokedById = JSON.stringify(byName('revokeToken')) === JSON.stringify([[5]]);
    checks.askedForClosedTokens = byName('listTokens').some((a) => a[0] && a[0].includeClosed === true);
    checks.noCallCarriesTheToken = !JSON.stringify(calls).includes('Abcdefghijklmnopqrstuvwxyz0123456789');
    checks.noCspViolation = csp.length === 0;

    const ok = Object.values(checks).every(Boolean);
    console.log(JSON.stringify({ ok, checks, violations: csp.slice(0, 5) }, null, 2));
    app.exit(ok ? 0 : 1);
});
