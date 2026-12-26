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
//   Run: npm run test:tokens   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, open, finish } = require('./screen');

const TOKEN = `nte2.Abcdefghijklmnopqrstuvwxyz0123456789_-ABCDE.${'M'.repeat(400)}`;
const PIN = `sha256:${'ab'.repeat(32)}`;
process.env.NT_TEST_JOIN_TOKEN = TOKEN;
process.env.NT_TEST_PIN = PIN;

app.whenReady().then(async () => {
    const { js, until, violations } = await open('tokens-stub-preload.js');
    const checks = {};
    const rows = "[...document.querySelectorAll('#tokens-content .token-row')]";
    const calls = async (name) => (await js('window.__tokenCalls()')).filter((c) => c.name === name).map((c) => c.args);

    await js("switchTab('tokens'); 0;");
    await until('the open token', `${rows}.length === 1`);
    checks.listsOpenTokens = await js(`(() => {
        const [row] = ${rows};
        return row.textContent.includes('GPU worker') && row.querySelector('.chip').textContent === 'Open' && !!row.querySelector('.btn-revoke-token');
    })()`);

    await js("document.getElementById('tokens-show-closed').click(); 0;");
    await until('the used token too', `${rows}.length === 2`);
    checks.showsClosedTokens = await js(`(() => {
        const row = ${rows}[1];
        return row.textContent.includes('nd-0123456789abcdef') && !row.querySelector('.btn-revoke-token');
    })()`);

    await js("document.getElementById('btn-create-token').click(); 0;");
    await until('the window that creates a token', "document.getElementById('btn-token-submit')");
    await js("document.getElementById('token-ttl').value = '3600'; document.getElementById('btn-token-submit').click(); 0;");
    await until('the new token', "(document.getElementById('token-plaintext') || {}).textContent");
    checks.showsTheTokenOnce = await js(`document.getElementById('token-plaintext').textContent === ${JSON.stringify(TOKEN)}
        && document.querySelector('.token-pin').textContent.includes(${JSON.stringify(PIN)})
        && !document.getElementById('btn-token-submit').checkVisibility()`);
    await js("document.getElementById('btn-save-token').click(); 0;");
    await until('the token being saved', "window.__tokenCalls().some((c) => c.name === 'saveEnrolmentToken')");
    await js("closeDialog(); 0;");
    await until('the token being forgotten', "window.__tokenCalls().some((c) => c.name === 'forgetEnrolmentToken')");
    checks.tokenGoneFromThePage = await js(`!document.documentElement.outerHTML.includes(${JSON.stringify(TOKEN.slice(5, 40))})`);

    await until('the list again', `${rows}.some((r) => r.querySelector('.btn-revoke-token'))`);
    await js("document.querySelector('#tokens-content .btn-revoke-token').click(); 0;");
    await until('the question', "document.querySelector('.dialog .btn-danger')");
    checks.revokingAsksFirst = (await calls('revokeToken')).length === 0;
    await js("document.querySelector('.dialog .btn-danger').click(); 0;");
    await until('the token being revoked', "window.__tokenCalls().some((c) => c.name === 'revokeToken')");

    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    checks.createdWithTheChoices = same(await calls('createToken'), [[{ role: 'rpc_worker', ttlSeconds: 3600 }]]);
    checks.savedByIdOnly = same(await calls('saveEnrolmentToken'), [[7]]);
    checks.forgottenOnClose = same(await calls('forgetEnrolmentToken'), [[7]]);
    checks.revokedById = same(await calls('revokeToken'), [[5]]);
    checks.askedForClosedTokens = (await calls('listTokens')).some((a) => a[0] && a[0].includeClosed === true);
    checks.noCallCarriesTheToken = !JSON.stringify(await js('window.__tokenCalls()')).includes('Abcdefghijklmnopqrstuvwxyz0123456789');
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
