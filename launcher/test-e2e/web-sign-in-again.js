// =============================================================================
// FILE: launcher/test-e2e/web-sign-in-again.js
// PURPOSE:
//   A step that needs a recent sign-in (#571), on the web pages, in a real
//   window: the Coordinator refuses it, the page asks the person to confirm
//   that it's them (confirm-person.js), they do in a second window (the last
//   page of app/signin.py, with signed-in-again.js), that window closes, and
//   the same request is sent again with what was typed.
//
//   Run: npm run test:web-sign-in-again   (needs a display).
//   test/screens.test.js runs it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { BrowserWindow } = require('electron');
const { app, visit, finish } = require('./screen');
const { webApp } = require('./web-app');

let recent = false;
let confirms = true; // whether the person signs in, in the second window
const made = [];

function answer({ method, pathname, body, json, res }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    if (pathname === '/auth/again') { recent = confirms; res.writeHead(303, { Location: confirms ? '/confirmed' : '/keycloak' }); res.end(); return true; }
    if (!pathname.startsWith('/ui/keys/')) return false;
    if (method === 'GET') return json(pathname.endsWith('/identity/me') ? { principal_id: 'prn_1', roles: ['member'], workspaces: [{ workspace_id: 'wsp_1', name: 'Team', role: 'member' }] } : { keys: made, may_make: true, max_days: 365, administers: false });
    if (!recent) {
        res.writeHead(401, { 'Content-Type': 'application/json', 'WWW-Authenticate': 'Bearer error="insufficient_user_authentication", max_age="900"' });
        res.end(JSON.stringify({ detail: "Confirm that it's you" }));
        return true;
    }
    made.push(JSON.parse(body));
    return json({ key: 'ntk_c_once', ...made.at(-1) }, 201);
}

app.whenReady().then(async () => {
    const site = await webApp({
        '/keys': ['keys.html', { user_name: 'ada' }],
        '/confirmed': ['signin.html', { title: 'Thank you', text: 'You can close this window.', again: 'yes' }],
        '/keycloak': ['signin.html', { title: 'Sign in' }],
    }, answer);
    const checks = {};
    const p = await visit(`${site.base}/keys`);
    const ask = "document.querySelector('dialog.confirm-person')";
    const press = (word) => p.click(`[...${ask}.querySelectorAll('button')].find((b) => b.textContent === '${word}')`);
    // The page's own way to send something, with what a person typed.
    const send = () => p.js("window.last = null; call('POST', '/application-keys', { name: 'laptop' }).then((r) => { window.last = r; }); 0;");

    confirms = false;
    await send();
    await p.until('the question', `${ask}?.open`);
    if (process.env.SHOTS) {
        for (let i = 0; i < 2; i += 1) fs.writeFileSync(path.join(process.env.SHOTS, 'web-confirm-person.png'), (await p.win.webContents.capturePage()).toPNG());
    }
    await press('Sign in again');
    await p.until('that it waits', `${ask}.textContent.includes('Waiting for you')`);
    await press('Cancel');
    await p.until('the refusal', 'window.last');
    checks.cancelIsNo = await p.js("window.last.status === 401 && window.last.data.detail === \"Confirm that it's you\"") && made.length === 0;
    checks.staysOnThePage = await p.js("location.pathname === '/keys'");
    for (const w of BrowserWindow.getAllWindows()) if (w !== p.win) w.destroy();

    confirms = true;
    await send();
    await p.until('the question', `${ask}?.open`);
    await press('Sign in again');
    await p.until('the answer', 'window.last');
    checks.theSameRequestWentAgain = JSON.stringify(made) === '[{"name":"laptop"}]' && await p.js('window.last.ok && window.last.status === 201');
    checks.theQuestionIsGone = await p.js(`!${ask}`);
    for (let i = 0; i < 100 && BrowserWindow.getAllWindows().length > 1; i += 1) await new Promise((r) => setTimeout(r, 50));
    checks.theSecondWindowClosedItself = BrowserWindow.getAllWindows().length === 1;

    // Now it is recent: nothing is asked.
    await send();
    await p.until('the answer', 'window.last');
    checks.notAskedAgain = made.length === 2 && await p.js(`!${ask}`);
    checks.noCspViolation = p.violations.length === 0;
    finish(checks, { violations: p.violations });
});
