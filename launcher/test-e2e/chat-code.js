// =============================================================================
// FILE: launcher/test-e2e/chat-code.js
// PURPOSE:
//   "Calculate with code" (#648) in the real Launcher page with a stand-in for
//   the main process (chat-stream-stub-preload.js). It checks:
//     - only a model that is made for tools offers it, off at first, and it
//       stays off with the reason where no code can run;
//     - the question says that code may run;
//     - each piece of code can be opened above the answer, as plain text.
//   Prints a JSON summary and exits 1 on any failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

const CODE = 'rows = 3\nprint("<img src=x onerror=\'document.title=1\'>" * rows)\u202e';
process.env.NT_TEST_MODELS = JSON.stringify(['other.gguf', 'known.gguf']);
const step = (ok) => ({ step: { tool: 'run_python', path: '', text: '', ok, code: CODE } });
process.env.NT_TEST_STREAMS = JSON.stringify([[step(false), step(true), 'It is 42.'], ['Hello.']]);

app.whenReady().then(async () => {
    const checks = {};
    const { win, js, until, violations } = await open('chat-stream-stub-preload.js');
    const box = "document.getElementById('chat-code')";
    const ask = async (text, n) => {
        await js(`(() => { const b = document.getElementById('chat-input'); b.value = '${text}'; b.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
        await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
        await js('window.__chatSend(9); window.__chatEnd({}); 0;');
        await until('the answer', `document.querySelectorAll('.message-assistant').length === ${n} && document.getElementById('chat-stop').style.display === 'none'`);
    };

    await js("switchTab('chat'); 0;");
    await until('the models', "document.getElementById('chat-model')?.options.length === 2");
    checks.notForEveryModel = await js(`!${box}.checkVisibility()`);
    await js("(() => { const s = document.getElementById('chat-model'); s.value = 'node:known.gguf'; s.dispatchEvent(new Event('change')); })()");
    checks.offAtFirst = await js(`${box}.checkVisibility() && !${box}.checked`);
    await js(`window.__chatAgent({ python: { available: false, why: 'not on this computer' } }); ${box}.click(); 0;`);
    await until('why not', '/Not possible: not on this computer/.test(document.body.textContent)');
    checks.staysOff = await js(`!${box}.checked`);
    await js(`window.__chatAgent({ python: { available: true, why: '' } }); ${box}.click(); 0;`);
    await until('that it is on', `${box}.checked`);

    await ask('How much?', 1);
    checks.theSteps = JSON.stringify(await js("[...document.querySelectorAll('.message-steps li')].map((li) => li.firstChild.textContent)")) === JSON.stringify(['🧮 Ran code, which failed', '🧮 Ran code']);
    const code = "document.querySelectorAll('.message-code')[1]";
    checks.closedAtFirst = await js(`!${code}.open`);
    await js(`${code}.querySelector('summary').click(); 0;`);
    await until('the code', `${code}.open`);
    checks.asPlainText = await js(`${code}.querySelector('pre').textContent`) === CODE.replace('\u202e', '⟦U+202E⟧');
    if (process.env.SHOTS) {
        await js('new Promise((r) => setTimeout(r, 500))');
        await win.webContents.capturePage();
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/chat-code.png`, (await win.webContents.capturePage()).toPNG());
    }
    await js(`${box}.click(); 0;`);
    await ask('Hello', 2);
    checks.askedFor = JSON.stringify((await js("window.__chatCalls().filter((c) => c.name === 'nodeChatStream').map((c) => c.args)")).map(([, body]) => body.code || null)) === '[true,null]';
    checks.nothingRuns = await js('document.title') !== '1';
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
