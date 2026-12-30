// =============================================================================
// FILE: launcher/test-e2e/web-speech.js
// PURPOSE:
//   Choosing the model of the speech service (#779, speech-admin.js) in a real
//   window of the console: another model is asked for, downloaded, fails, goes
//   on and is in use. The server's visits come when the test says so.
//
//   Run: npm run test:web-speech   (needs a display). test/screens.test.js runs
//   it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const server = require('./models-stand-in')(EVIL);

function answer({ method, pathname, body, json }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    if (!pathname.startsWith('/admin/api/coordinator/model-store')) return false;
    return json(...server.answer(method, body));
}

app.whenReady().then(async () => {
    const person = { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' };
    const site = await webApp({
        '/admin': ['admin.html', { ...person, asr_service_url: 'http://asr:9000', own_speech: 'yes' }],
        '/elsewhere': ['admin.html', { ...person, asr_service_url: 'http://10.0.0.5:9000' }],
    }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=voice`);
    const box = "document.querySelector('.speech-admin')";
    const buttons = (text) => `[...${box}.querySelectorAll('button')].filter((b) => b.textContent === ${JSON.stringify(text)})`;
    const press = (text) => p.js(`${buttons(text)}[0].click(); 0;`);
    const says = (text) => `${box}?.textContent.includes(${JSON.stringify(text)})`;
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 900))');
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };

    await p.until('the speech models', `${says('Listens A')} && ${says('Listens B')}`);
    checks.oneIsInUse = await p.js(`[...${box}.querySelectorAll('li')].filter((l) => l.textContent.includes('✅ In use')).map((l) => l.querySelector('strong').textContent).join() === 'Listens A'`);
    checks.saysWhatItIs = await p.js(`${says('Languages: English and German')} && ${says('2.5 GB · Apache-2.0 · Example (Germany)')}`);
    checks.noRoomNoButton = await p.js(`${says('No room on the disk')} && ${buttons('Use this one')}.length === 1`);
    await picture('speech.png');

    await press('Use this one');
    checks.asksFirst = await p.js(`${says('downloads 2.5 GB first, and the present model goes on working')} && document.activeElement === ${buttons('Not now')}[0]`);
    await press('Not now');
    checks.nothingYet = server.asked.length === 0;
    await press('Use this one');
    await press('Use it');
    await p.until('that it waits', says('The speech service gets the model Listens B'));
    checks.asksForThatModel = JSON.stringify(server.asked) === JSON.stringify([['POST', { what: 'speech', model: 'speech-new' }]]);
    server.come({ bytes: 1e9, speed: 30e6 });
    await p.until('how far it is', `${says('⬇️ Downloading Listens B')} && ${says('1.0 GB of 2.5 GB · 30 MB/s')}`);
    checks.oneAtATime = await p.js(`${buttons('Use this one')}.length === 0 && ${says('✅ In use')}`);
    await picture('speech-downloading.png');
    server.come({ bytes: 2.5e9, state: 'starts' });
    await p.until('that it starts', says('The speech service starts with Listens B'));
    checks.noButtonsThen = await p.js(`${box}.querySelectorAll('button').length === 0`);
    server.come({ state: 'failed', code: 'speech_fails' });
    await p.until('why it is not in use', `${says('⚠️ Not in use: Listens B')} && ${says('got its old one back')}`);
    await press('Go on');
    await p.until('that it waits', says('The download goes on'));
    server.come('speaks');
    await p.until('that it is in use', says('The microphone of the chat uses Listens B now.'));
    checks.theOldOneCanComeBack = await p.js(`${says('on the server already')} && ${buttons('Use this one')}.length === 1`);
    checks.isText = await p.js("document.title !== 'owned' && !document.querySelector('.speech-admin img')");

    // Who may only look has no buttons; the module can be off; another speech
    // service has a model of its own.
    server.now.may_change = false;
    const q = await visit(`${site.base}/admin?tab=voice`);
    await q.until('the speech models', says('Listens A'));
    checks.onlyLooking = await q.js(`${box}.querySelectorAll('button').length === 0`);
    server.now.report.speech.on = false;
    const off = await visit(`${site.base}/admin?tab=voice`);
    await off.until('that it is off', says('nettrades modules add speech'));
    const other = await visit(`${site.base}/elsewhere?tab=voice`);
    await other.until('the page', "document.getElementById('asr-url').textContent === 'http://10.0.0.5:9000'");
    checks.anotherServiceHasNoList = await other.js(`!${box}`);

    const all = [p, q, off, other].flatMap((one) => one.violations);
    checks.pagesFollowThePolicy = all.length === 0;
    finish(checks, { violations: all });
});
