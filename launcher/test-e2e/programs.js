// =============================================================================
// FILE: launcher/test-e2e/programs.js
// PURPOSE:
//   Programs with tools (#646) in the real Launcher page with a stand-in for
//   the main process (chat-stream-stub-preload.js). It checks:
//     - adding one from a block of JSON: what can't be read says why, a value
//       isn't shown, and a name is there once;
//     - it waits for a yes, then its tools do, in its own words as plain text;
//     - only a tool that says it only reads can be used without asking;
//     - the chat offers it once it is ready, and asks for it only when it is on;
//     - one that changed or doesn't work says so.
//   Prints a JSON summary and exits 1 on any failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

const EVIL = '<img src=x onerror="document.title=1">';
process.env.NT_TEST_MODELS = JSON.stringify(['other.gguf', 'known.gguf']);
process.env.NT_TEST_STREAMS = JSON.stringify([[{ step: { program: 'notes', tool: 'find', ok: true } }, 'Found it.'], ['Hello.']]);
const parameters = { type: 'object', properties: { text: { type: 'string' } } };
process.env.NT_TEST_TOOLS = JSON.stringify([
    { name: 'find', title: 'Find notes', description: `Finds notes ${EVIL}\u202e`, parameters, digest: 'a', use: '', reads: true },
    { name: 'add', description: 'Adds a line', parameters, digest: 'b', use: '', reads: false }]);
const BLOCK = JSON.stringify({ mcpServers: { Notes: { command: 'notes-server', args: ['--folder', '/home/me/my notes'], env: { TOKEN: 'hush-hush' } } } });

app.whenReady().then(async () => {
    const checks = {};
    const { win, js, until, violations } = await open('chat-stream-stub-preload.js');
    const show = (tab) => js(`switchTab('${tab}'); 0;`);
    const card = "document.querySelector('[data-program=\"notes\"]')";
    const words = `${card}.textContent`;
    const calls = (name) => js(`window.__chatCalls().filter((c) => c.name === '${name}').map((c) => c.args)`);
    const press = (does) => js(`${card}.querySelector('[data-does="${does}"]').click(); 0;`);
    const paste = (text) => js(`document.getElementById('program-text').value = ${JSON.stringify(text)}; document.getElementById('program-read').click(); 0;`);
    const how = (tool) => `${card}.querySelector('[data-tool="${tool}"] select')`;
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await js('new Promise((r) => setTimeout(r, 400))');
        await win.webContents.capturePage();
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/${name}.png`, (await win.webContents.capturePage()).toPNG());
    };

    await show('programs');
    await until('the button', "document.getElementById('program-add')");
    await js("document.getElementById('program-add').click(); 0;");
    await until('the box', "document.getElementById('program-text')");
    await paste('{"mcpServers": {"far": {"url": "https://example.org"}}}');
    checks.saysWhatIsWrong = await js("/“far” is on another computer/.test(document.querySelector('.dialog').textContent)");
    await paste(BLOCK);
    await until('what was read', "document.getElementById('program-save')");
    checks.whatWasRead = await js("document.querySelector('.program-name').value === 'notes' && /notes-server --folder .\\/home\\/me\\/my notes./.test(document.querySelector('.dialog').textContent)");
    checks.valueIsHidden = await js("document.querySelector('[data-setting=\"TOKEN\"]').type === 'password' && !document.querySelector('.dialog').textContent.includes('hush')");
    await js("document.querySelector('.program-name').value = 'My Notes'; document.getElementById('program-save').click(); 0;");
    await until('that the name is wrong', "/small letters/.test(document.querySelector('.dialog').textContent)");
    await picture('programs-add');
    await js("document.querySelector('.program-name').value = 'notes'; document.getElementById('program-save').click(); 0;");
    await until('the program', card);
    checks.whatIsAdded = JSON.stringify(await calls('nodeProgramPut')) === JSON.stringify([['notes', { command: 'notes-server', args: ['--folder', '/home/me/my notes'], settings: { TOKEN: 'hush-hush' } }]]);
    checks.waits = await js(`/Waits for you/.test(${words}) && /has never run/.test(${words}) && !${card}.querySelector('.switch')`);
    checks.command = await js(`${card}.querySelector('.program-command').textContent`) === 'notes-server --folder "/home/me/my notes"';
    await picture('programs-waits');

    // The same name again.
    await js("document.getElementById('program-add').click(); 0;");
    await paste('notes');
    await js("document.getElementById('program-save').click(); 0;");
    await until('that there is one', "/There is a program “notes” already/.test(document.querySelector('.dialog').textContent)");
    await js('closeDialog(); 0;');

    // The chat doesn't offer it yet.
    await show('chat');
    const box = "document.getElementById('chat-programs')";
    await until('the models', "document.getElementById('chat-model')?.options.length === 2");
    await js("(() => { const s = document.getElementById('chat-model'); s.value = 'node:known.gguf'; s.dispatchEvent(new Event('change')); })()");
    checks.notInTheChatYet = await js(`!${box}.checkVisibility()`);

    await show('programs');
    await until('the program again', card);
    await press('allow');
    await until('its tools', `${card}.querySelectorAll('[data-tool]').length === 2`);
    checks.toolsWaitToo = await js(`/Waits for you/.test(${words}) && ${card}.querySelector('.program-tools').open && !${card}.querySelector('select') && ${card}.querySelector('[data-tool="add"] details').open`);
    checks.itsWords = await js(`${card}.querySelector('[data-tool="find"] .tool-says').textContent`) === `Finds notes ${EVIL}⟦U+202E⟧`;
    await picture('programs-tools');
    await press('approve');
    await until('that it is ready', `/Ready/.test(${words})`);
    checks.approvals = JSON.stringify(await calls('nodeProgramApprove')) === JSON.stringify([['notes', 'program-1'], ['notes', 'tools-1']]);
    checks.asksAtFirst = await js(`${how('find')}.value === 'ask' && ${how('add')}.value === 'ask'`);
    checks.withoutAsking = await js(`[...${how('find')}.options].map((o) => o.value).join() + '|' + [...${how('add')}.options].map((o) => o.value).join()`) === 'off,ask,always|off,ask';
    await js(`(() => { const s = ${how('find')}; s.value = 'always'; s.dispatchEvent(new Event('change')); })()`);
    await until('that it counts', `window.__chatCalls().some((c) => c.name === 'nodeProgramUse' && c.args[1].tools.find === 'always') && ${how('find')}?.value === 'always'`);
    checks.staysOpen = await js(`${card}.querySelector('.program-tools').open`);
    await picture('programs-ready');

    // In the chat it is off at first.
    await show('chat');
    await until('the switch', `${box}?.checkVisibility()`);
    checks.offAtFirst = await js(`!${box}.checked`);
    const send = (text) => js(`(() => { const b = document.getElementById('chat-input'); b.value = '${text}'; b.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
    const answered = async (n) => {
        await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
        await js('window.__chatSend(9); window.__chatEnd({}); 0;');
        await until('the answer', `document.querySelectorAll('.message-assistant').length === ${n} && document.getElementById('chat-stop').style.display === 'none'`);
    };
    await js(`${box}.click(); 0;`);
    await until('which ones', "[...document.querySelectorAll('.chat-files button')].some((b) => b.checkVisibility() && b.textContent === 'notes')");
    await send('Find it');
    await answered(1);
    checks.theStep = await js("document.querySelector('.message-steps li').textContent") === '🔧 Used notes: find';
    await picture('programs-chat');
    await js(`${box}.click(); 0;`);
    await send('Hello');
    await answered(2);
    checks.askedFor = JSON.stringify((await calls('nodeChatStream')).map(([, body]) => body.programs || null)) === '[["notes"],null]';

    // Changed, broken, and gone.
    const was = { name: 'notes', command: 'notes-server', args: [], settings: [], on: true, tools: [] };
    const again = async (more) => { await js(`window.__chatPrograms(${JSON.stringify([{ ...was, ...more }])}); switchTab('home'); switchTab('programs'); 0;`); await until('the program', card); };
    await again({ state: 'program', digest: 'x', why: 'the program was changed since you approved it' });
    checks.changed = await js(`/The program was changed since you approved it\\. It doesn't run until you allow it again/.test(${words})`);
    await again({ state: 'broken', why: 'it stopped at once', said: `no folder ${EVIL}` });
    checks.broken = await js(`/it stopped at once/.test(${words}) && ${card}.querySelector('pre').textContent`) === `no folder ${EVIL}`;
    await again({ state: 'forbidden', why: 'your organisation has not allowed this program' });
    checks.forbidden = await js(`/your organisation has not allowed this program/.test(${words}) && !${card}.querySelector('[data-does="allow"]')`);
    await press('remove');
    await until('the question', "document.querySelector('.dialog .btn-danger')");
    await js("document.querySelector('.dialog .btn-danger').click(); 0;");
    await until('that it is gone', `!${card} && document.getElementById('program-add')`);
    checks.nothingRuns = await js('document.title') !== '1';
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
