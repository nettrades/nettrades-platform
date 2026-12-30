// =============================================================================
// FILE: launcher/test-e2e/my-keys.js
// PURPOSE:
//   Somebody's own keys for the models of their organisation (#369), under
//   Connect apps: signed out, a button to sign in; signed in, a key is made,
//   shown once, listed and revoked, and a refusal is a plain sentence. The
//   same panel on the web page /keys is in web-pages.js.
//
//   Run: npm run test:my-keys   (needs a display). test/screens.test.js runs
//   it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, open, finish } = require('./screen');

app.whenReady().then(async () => {
    const { win, js, until, click, violations } = await open('my-keys-stub-preload.js');
    const checks = {};
    const card = "document.getElementById('my-keys-section')";
    const says = (text) => `${card}?.textContent.includes(${JSON.stringify(text)})`;
    const button = (text) => `[...${card}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(text)})`;
    const key = 'ntk_c_shown-once-WXYZ';

    await js("switchTab('connect'); 0;");
    await until('that a sign-in is needed', says('You need to be signed in to your organisation'));
    checks.nothingIsAskedWithoutIt = (await js('stand.asked()')).length === 0;
    await click("document.getElementById('my-keys-sign-in')");
    await until('the place to sign in', "document.getElementById('sign-in-address')");

    await js("stand.enter(); switchTab('connect'); 0;");
    await until('who it is', says('You are signed in to ai.example.org as Mia <img'));
    await until('the button', button('New key'));
    await click(button('New key'));
    await until('the form', `${card}.querySelector('form')`);
    await js(`${card}.querySelector('form input[type="text"]').value = 'Editor'; 0;`);
    const submit = () => js(`${card}.querySelector('form').requestSubmit(); 0;`);
    for (const [status, detail] of [[403, 'your administrator makes the keys here'], [422, 'a key can last 365 days at most'], [429, 'too many keys in a short time'], [401, "Confirm that it's you"]]) {
        await js(`stand.refuse(${status}, ${JSON.stringify(detail)}); 0;`);
        await submit();
        await until(`the refusal ${status}`, says(detail));
    }
    await submit();
    await until('the new key', says(key));
    checks.withItsAddress = await js(says('https://ai.example.org/api/v1'));
    checks.andTheOneForAnthropic = await js(`[...${card}.querySelectorAll('*')].some((e) => !e.children.length && e.textContent.trim() === 'https://ai.example.org/api')`);
    checks.asked = JSON.stringify((await js('stand.asked()')).filter(([m]) => m === 'POST').at(-1)).includes('"name":"Editor"');
    if (process.env.SHOTS) {
        await js(`${card}.scrollIntoView(); 0;`);
        for (let i = 0; i < 2; i += 1) fs.writeFileSync(path.join(process.env.SHOTS, 'my-keys.png'), (await win.webContents.capturePage()).toPNG());
    }
    await js("switchTab('home'); switchTab('connect'); 0;");
    await until('it in the list', says('Editor'));
    checks.shownOnce = !(await js(`document.documentElement.outerHTML.includes('${key}')`));
    checks.keptNowhere = !(await js(`JSON.stringify([{ ...localStorage }, { ...sessionStorage }]).includes('${key}')`));

    await click(button('Revoke'));
    await until('the question', `${card}.querySelector('form')`);
    await submit();
    await until('that it is gone', `!${button('Revoke')} && ${button('New key')}`);
    checks.revoked = (await js('stand.asked()')).some(([m, p]) => m === 'POST' && p === `/application-keys/key_${'3'.repeat(26)}/revoke`);
    checks.nothingReadAsHtml = await js(`document.title !== 'owned' && !${card}.querySelector('img')`);
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
