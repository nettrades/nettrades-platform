// =============================================================================
// FILE: launcher/test-e2e/sign-in.js
// PURPOSE:
//   Signing in to the organisation on the screen (#377), Settings, General:
//   the button, the wait for the browser, Cancel, a refusal, who is signed
//   in, Sign out, and the message when the sign-in ended by itself. What the
//   main process does is in test/sign-in.test.js. Also the question
//   "Confirm that it's you" (#571, confirm-person.js).
//
//   Run: npm run test:sign-in   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, open, finish } = require('./screen');

app.whenReady().then(async () => {
    const { win, js, until, click, violations } = await open('sign-in-stub-preload.js');
    const checks = {};
    const screen = "document.querySelector('.tab-content.active')";
    const has = (id) => `!!document.getElementById('${id}')`;
    const toast = (words) => `[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes(${JSON.stringify(words)}))`;
    await js("switchTab('settings'); 0;");
    await until('the button', has('sign-in'));
    checks.addressIsThere = await js("document.getElementById('sign-in-address').value") === 'https://ai.example.org';

    await js("document.getElementById('sign-in-address').value = ' https://ki.example.org '; 0;");
    await click("document.getElementById('sign-in')");
    await until('the wait for the browser', has('sign-in-cancel'));
    checks.saysWhereToGoOn = await js(`${screen}.textContent.includes('Sign in on the page that opened in your browser')`);
    await click("document.getElementById('sign-in-cancel')");
    await until('the button again', has('sign-in'));
    checks.cancelIsNoError = !(await js("!!document.querySelector('.toast')"));

    await click("document.getElementById('sign-in')");
    await until('the wait', has('sign-in-cancel'));
    await js("stand.refuse('your account is not invited to this Coordinator'); 0;");
    await until('why not', toast('Not signed in: your account is not invited'));
    await until('the button', has('sign-in'));

    await click("document.getElementById('sign-in')");
    await until('the wait', has('sign-in-cancel'));
    await js("stand.signedIn({ id: 'prn_1', name: 'Ada <b>L.</b>', email: 'ada@example.org', roles: ['admin', 'member'], leads: true }); 0;");
    await until('who it is', has('sign-out'));
    checks.saysWhoAndWhere = await js(`${screen}.textContent.includes('You are signed in to ai.example.org as Ada <b>L.</b> (admin).')`);

    await click("document.getElementById('sign-out')");
    await until('the button', has('sign-in'));
    checks.saysTheCoordinatorWasNotTold = await js(toast('The Coordinator could not be told'));

    await js("stand.end('your sign-in has ended. Sign in again'); switchTab('home'); 0;");
    await until('that it ended', toast('Your organisation: your sign-in has ended'));
    await js("[...document.querySelectorAll('.toast button')].find((b) => b.textContent === 'Sign in').click(); 0;");
    await until('the reason in Settings', `${screen}.textContent.includes('Your sign-in has ended. Sign in again.')`);
    checks.calls = JSON.stringify(await js('stand.calls()')) === JSON.stringify([['begin', 'https://ki.example.org'], ['cancel'], ['begin', 'https://ai.example.org'], ['begin', 'https://ai.example.org'], ['out']]);

    // Before a step that needs a recent sign-in: refused once, then confirmed.
    const ask = "document.querySelector('dialog.confirm-person')";
    const press = (word) => click(`[...${ask}.querySelectorAll('button')].find((b) => b.textContent === '${word}')`);
    const ends = async () => (await js('stand.calls()')).filter(([what]) => what === 'confirm-end').map(([, yes]) => yes);
    await js('stand.confirm(); stand.confirm(); 0;');
    await until('the question', `${ask}?.open`);
    checks.oneQuestionForTwoRequests = await js("document.querySelectorAll('dialog.confirm-person').length") === 1;
    await press('Sign in again');
    await until('that it waits', `${ask}.textContent.includes('Waiting for you')`);
    await js("stand.confirmed({ ok: false, error: 'that is the account of Bo <b>x</b>' }); 0;");
    await until('why not', `${ask}.textContent.includes('Not confirmed: that is the account of Bo <b>x</b>')`);
    if (process.env.SHOTS) {
        for (let i = 0; i < 2; i += 1) fs.writeFileSync(path.join(process.env.SHOTS, 'confirm-person.png'), (await win.webContents.capturePage()).toPNG());
    }
    await press('Try again');
    await js('stand.confirmed({ ok: true }); 0;');
    await until('that it is over', `!${ask}`);
    await until('the answer', "stand.calls().filter(([what]) => what === 'confirm-end').length === 2");
    checks.bothGoOn = JSON.stringify(await ends()) === '[true,true]';
    await js('stand.confirm(); 0;');
    await until('the question', `${ask}?.open`);
    await press('Cancel');
    await until('the answer', "stand.calls().filter(([what]) => what === 'confirm-end').length === 3");
    checks.cancelIsNo = (await ends()).at(-1) === false && await js(`!${ask}`);
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
