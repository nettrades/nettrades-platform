// =============================================================================
// FILE: launcher/test-e2e/chat-files.js
// PURPOSE:
//   "Look in my files" (#645) in the real Launcher page with a stand-in for
//   the main process (chat-stream-stub-preload.js). It checks:
//     - only a model that is made for tools offers it, and it is off at first;
//     - the first time, the person chooses a folder; without one it stays off;
//     - the question asks for it, and what the model looked at stands above
//       its answer, as plain text;
//     - Settings, Privacy shows the folders and the record, adds and removes;
//     - an organisation that doesn't allow it is told so.
//   Prints a JSON summary and exits 1 on any failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

const EVIL = '<img src=x onerror="document.title=1">';
process.env.NT_TEST_MODELS = JSON.stringify(['other.gguf', 'known.gguf']);
process.env.NT_TEST_FOLDERS = JSON.stringify(['/home/me/reports', '/home/me/notes']);
process.env.NT_TEST_STREAMS = JSON.stringify([
    [{ step: { tool: 'search_files', path: '', text: `budget ${EVIL}`, ok: true } }, { step: { tool: 'read_file', path: 'reports/none.txt', text: '', ok: false } }, 'It is 10 (reports/plan.txt).'],
    ['Hello.'],
]);

app.whenReady().then(async () => {
    const checks = {};
    const { win, js, until, violations } = await open('chat-stream-stub-preload.js');
    const show = (tab) => js(`switchTab('${tab}'); 0;`);
    const box = "document.getElementById('chat-files')";
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await js('new Promise((r) => setTimeout(r, 400))');
        await win.webContents.capturePage();
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/${name}.png`, (await win.webContents.capturePage()).toPNG());
    };
    const model = (id) => js(`(() => { const s = document.getElementById('chat-model'); s.value = 'node:${id}'; s.dispatchEvent(new Event('change')); })()`);
    const send = (text) => js(`(() => { const b = document.getElementById('chat-input'); b.value = '${text}'; b.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
    const calls = (name) => js(`window.__chatCalls().filter((c) => c.name === '${name}').length`);

    await show('chat');
    await until('the models', "document.getElementById('chat-model')?.options.length === 2");
    checks.notForEveryModel = await js(`!${box}.checkVisibility()`);
    await model('known.gguf');
    checks.offAtFirst = await js(`${box}.checkVisibility() && !${box}.checked`);

    // The organisation doesn't allow it.
    await js("window.__chatAgent({ available: false, why: 'your organisation has not allowed it' }); 0;");
    await js(`${box}.click(); 0;`);
    await until('why it is not possible', "/your organisation has not allowed it/.test(document.querySelector('.toasts').textContent)");
    checks.staysOff = await js(`!${box}.checked`) && await calls('nodeAgentAdd') === 0;
    await show('privacy');
    await until('the same in Settings', "/Not possible now: your organisation has not allowed it/.test(document.querySelector('.tab-content.active').textContent)");
    checks.nothingToAdd = await js("!document.getElementById('agent-add')");
    await js("window.__chatAgent({ available: true, why: '' }); 0;");

    // The first time, the person chooses a folder.
    await show('chat');
    await until('the chat', `${box}?.checkVisibility()`);
    await js(`${box}.click(); 0;`);
    await until('the folder', `${box}.checked && document.querySelector('.chat-files button').textContent === 'reports'`);
    await send('What is the budget?');
    await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
    await js('window.__chatSend(2); 0;');
    const list = "[...document.querySelectorAll('.message-steps li')].map((l) => l.textContent)";
    await until('what it looked at', `${list}.length === 2`);
    checks.shownWhileItWorks = await js(`${list}.join('|')`) === `🔎 Searched for “budget ${EVIL}”|📄 Read reports/none.txt: not possible`;
    await js('window.__chatSend(9); window.__chatEnd({}); 0;');
    await until('the answer', "/It is 10/.test(document.querySelector('.message-assistant .message-text')?.textContent)");
    checks.askedFor = await js("window.__chatCalls().find((c) => c.name === 'nodeChatStream').args[1].files") === true;
    await picture('chat-files');

    // Turned off, the next question doesn't ask for it.
    await js(`${box}.click(); 0;`);
    await send('Hello');
    await until('the second one', "document.getElementById('chat-stop').style.display !== 'none'");
    await js('window.__chatSend(9); window.__chatEnd({}); 0;');
    await until('its answer', "document.querySelectorAll('.message-assistant').length === 2 && document.getElementById('chat-stop').style.display === 'none'");
    checks.notAskedForThen = await js("!('files' in window.__chatCalls().filter((c) => c.name === 'nodeChatStream')[1].args[1])");

    // Settings: the folders and the record.
    await show('privacy');
    await until('the folder in Settings', "document.querySelector('[aria-label=\"Remove /home/me/reports\"]')");
    await js("document.getElementById('agent-add').click(); 0;");
    await until('another one', "document.querySelector('[aria-label=\"Remove /home/me/notes\"]')");
    // Changes are off for each folder until the person allows them.
    const may = "document.querySelector('[aria-label=\"Ask me about changes in /home/me/reports\"]')";
    checks.changesOffAtFirst = await js(`!${may}.checked`);
    await js(`${may}.click(); 0;`);
    await until('that it may', `window.__chatCalls().some((c) => c.name === 'nodeAgentChanges' && c.args[0] === '/home/me/reports' && c.args[1] === true) && ${may}.checked`);
    await js("window.__chatAgent({ changes: { available: false, why: 'your organisation has not allowed changes' } }); switchTab('home'); switchTab('privacy'); 0;");
    await until('why it may not', "/Not possible now: your organisation has not allowed changes/.test(document.querySelector('.tab-content.active').textContent)");
    checks.noBoxThen = await js(`!${may}`);
    await js("window.__chatAgent({ changes: { available: true, why: '' } }); switchTab('home'); switchTab('privacy'); 0;");
    await until('the boxes again', may);
    await js("document.querySelector('#agent-record summary').click(); 0;");
    await until('the record', "document.querySelectorAll('#agent-calls li').length === 2");
    checks.theRecord = await js("(() => { const [a, b] = document.querySelectorAll('#agent-calls li'); return /: the chat read a file$/.test(a.textContent) && /: another program searched \\(not allowed\\)$/.test(b.textContent); })()");
    await js("document.getElementById('agent-record').scrollIntoView({ block: 'center' }); 0;");
    await picture('chat-files-settings');
    await js("document.querySelector('[aria-label=\"Remove /home/me/reports\"]').click(); 0;");
    await until('that it is gone', "!document.querySelector('[aria-label=\"Remove /home/me/reports\"]') && document.querySelector('[aria-label=\"Remove /home/me/notes\"]')");

    // No folder and none chosen: it stays off.
    await js("document.querySelector('[aria-label=\"Remove /home/me/notes\"]').click(); 0;");
    await until('that there is none', "!document.querySelector('[aria-label^=\"Remove /home\"]')");
    await show('chat');
    await js(`${box}.click(); 0;`);
    await until('that it was asked', "window.__chatCalls().filter((c) => c.name === 'nodeAgentAdd').length === 3");
    await until('that it is off', `!${box}.checked`);
    checks.nothingRuns = await js('document.title') !== '1';
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
