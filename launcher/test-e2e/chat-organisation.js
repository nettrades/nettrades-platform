// =============================================================================
// FILE: launcher/test-e2e/chat-organisation.js
// PURPOSE:
//   "Ask my organisation's systems" (#829) in the real Launcher page with a
//   stand-in for the main process (chat-stream-stub-preload.js). It checks:
//     - the switch is there only when something is connected for the person,
//       and only for a model that is made for tools; it is off at first;
//     - when the administrator has switched it off by then, it stays off and
//       the page says why;
//     - the question says that these systems may be asked, and which was asked
//       stands above the answer.
//   Prints a JSON summary and exits 1 on any failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

process.env.NT_TEST_MODELS = JSON.stringify(['other.gguf', 'known.gguf']);
const step = (more) => ({ step: { organisation: true, tool: 'Leads and opportunities', systems: ['Our ERP'], ok: true, ...more } });
process.env.NT_TEST_STREAMS = JSON.stringify([[step({}), step({ ok: false, why: 'The Coordinator can\'t be reached (ECONNREFUSED).' }), 'Azure Interior.'], ['Hello.']]);

app.whenReady().then(async () => {
    const checks = {};
    const { win, js, until, violations } = await open('chat-stream-stub-preload.js');
    const box = "document.getElementById('chat-organisation')";
    const tools = [{ title: 'Leads and opportunities', systems: ['Our ERP'] }, { title: 'Contacts', systems: ['Our ERP', 'Old CRM'] }];
    const choose = (value) => js(`(() => { const s = document.getElementById('chat-model'); s.value = '${value}'; s.dispatchEvent(new Event('change')); })()`);
    const chat = async () => {
        await js("switchTab('home'); switchTab('chat'); 0;");
        await until('the models', "document.getElementById('chat-model')?.options.length === 2");
        await choose('node:known.gguf');
        await js('new Promise((r) => setTimeout(r, 100))');
    };
    const ask = async (text, n) => {
        await js(`(() => { const b = document.getElementById('chat-input'); b.value = '${text}'; b.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
        await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
        await js('window.__chatSend(9); window.__chatEnd({}); 0;');
        await until('the answer', `document.querySelectorAll('.message-assistant').length === ${n} && document.getElementById('chat-stop').style.display === 'none'`);
    };

    await chat();
    checks.notWithoutASystem = await js(`!${box}.checkVisibility()`);
    await js(`window.__chatConnected({ success: true, tools: ${JSON.stringify(tools)} }); 0;`);
    await chat();
    await until('the switch', `${box}.checkVisibility()`);
    checks.offAtFirst = await js(`!${box}.checked`);
    await choose('node:other.gguf');
    checks.notForEveryModel = await js(`!${box}.checkVisibility()`);
    await choose('node:known.gguf');

    await js(`window.__chatConnected({ success: false, error: 'your administrator hasn\\'t allowed it' }); ${box}.click(); 0;`);
    await until('why not', '/Not possible: your administrator hasn.t allowed it/.test(document.body.textContent)');
    checks.staysOff = await js(`!${box}.checked`);
    await js(`window.__chatConnected({ success: true, tools: ${JSON.stringify(tools)} }); ${box}.click(); 0;`);
    await until('that it is on', `${box}.checked`);
    checks.saysWhatLeaves = await js("/looks up goes to your organisation/.test(document.querySelector('.chat-where').textContent)");
    checks.namesTheSystems = await js(`/Our ERP, Old CRM/.test(${box}.closest('.chat-files').textContent)`);

    await ask('Which leads?', 1);
    checks.theSteps = JSON.stringify(await js("[...document.querySelectorAll('.message-steps li')].map((li) => li.textContent)"))
        === JSON.stringify(['🏢 Asked Our ERP: Leads and opportunities', '🏢 Leads and opportunities: The Coordinator can\'t be reached (ECONNREFUSED).']);
    if (process.env.SHOTS) {
        await js('new Promise((r) => setTimeout(r, 500))');
        await win.webContents.capturePage();
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/chat-organisation.png`, (await win.webContents.capturePage()).toPNG());
    }
    await js(`${box}.click(); 0;`);
    await ask('Hello', 2);
    checks.askedFor = JSON.stringify((await js("window.__chatCalls().filter((c) => c.name === 'nodeChatStream').map((c) => c.args)")).map(([, body]) => body.organisation || null)) === '[true,null]';
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
