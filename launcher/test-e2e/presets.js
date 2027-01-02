// =============================================================================
// FILE: launcher/test-e2e/presets.js
// PURPOSE:
//   "Instructions" above the chat (page/presets.js) in the real Launcher page,
//   with a stand-in for the main process (chat-stream-stub-preload.js):
//     - new ones are written, saved and used by the next question;
//     - they are kept with the chat, and another chat begins without them;
//     - when the saved ones are changed, an older chat keeps what it had;
//     - deleting asks first;
//     - what the NODE refuses is said in the dialog, which stays open;
//     - a name is shown as text;
//     - with a model of the organisation there is no menu, and nothing of them
//       is sent there.
//   Prints a JSON summary and exits 1 on any failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

process.env.NT_TEST_ENROLLED = '1';
process.env.NT_TEST_ORGANISATION = '["big-model"]';
process.env.NT_TEST_MODELS = JSON.stringify(['known.gguf']);
process.env.NT_TEST_STREAMS = JSON.stringify([['One.'], ['Two.'], ['Three.'], ['Four.'], ['Five.']]);

app.whenReady().then(async () => {
    const checks = {};
    const { win, js, until, violations } = await open('chat-stream-stub-preload.js');
    const menu = "document.getElementById('chat-instructions')";
    const shown = `${menu}.selectedOptions[0].textContent`;
    const names = () => js(`[...${menu}.options].map((o) => o.textContent)`);
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const pick = (id, name) => js(`(() => { const s = document.getElementById('${id}'); s.value = [...s.options].find((o) => o.textContent.includes(${JSON.stringify(name)})).value; s.dispatchEvent(new Event('change')); })()`);
    const press = (name) => js(`[...document.querySelectorAll('.dialog button')].find((b) => b.textContent === ${JSON.stringify(name)}).click(); 0;`);
    const write = (name, text) => js(`document.getElementById('instructions-name').value = ${JSON.stringify(name)}; document.getElementById('instructions-text').value = ${JSON.stringify(text)}; 0;`);
    const last = async (name) => (await js('window.__chatCalls()')).filter((c) => c.name === name).pop();
    const ask = async (text, answer) => {
        await js(`(() => { const box = document.getElementById('chat-input'); box.value = ${JSON.stringify(text)}; box.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
        await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
        await js('window.__chatSend(9); window.__chatEnd({}); 0;');
        await until(`the answer ${answer}`, `document.getElementById('chat-send').style.display !== 'none' && [...document.querySelectorAll('.message-assistant .message-text')].pop()?.textContent.includes('${answer}')`);
    };

    await until('the menu', `${menu}?.checkVisibility()`);
    checks.noneAtFirst = same(await names(), ['None', 'New…']) && await js("!document.getElementById('chat-instructions-edit').checkVisibility()");

    // New ones, and the NODE refuses the first try.
    await pick('chat-instructions', 'New…');
    await until('the dialog', "document.activeElement?.id === 'instructions-name'");
    checks.menuStays = await js(shown) === 'None';
    await write('Short', ' ');
    await press('Save');
    await until('why not', "/need a name and a text/.test(document.querySelector('.dialog [role=alert]').textContent)");
    await write('Short <img src=x onerror="window.__hacked = 1">', 'Be short.');
    await js('new Promise((r) => setTimeout(r, 300))');
    if (process.env.SHOTS) fs.writeFileSync(`${process.env.SHOTS}/presets-dialog.png`, (await win.webContents.capturePage()).toPNG());
    await press('Save');
    await until('that they are chosen', `!document.querySelector('.dialog') && ${shown}.startsWith('Short')`);
    checks.nameIsText = (await js(shown)).includes('<img') && await js('!window.__hacked');

    await ask('How long is a day?', 'One.');
    checks.theModelIsTold = same((await last('nodeChatStream')).args[1].messages, [{ role: 'system', content: 'Be short.' }, { role: 'user', content: 'How long is a day?' }]);
    checks.keptWithTheChat = (await js('window.__chatSaved()'))[0].instructions.text === 'Be short.';
    checks.notAmongTheMessages = await js("document.querySelectorAll('.message').length") === 2;
    if (process.env.SHOTS) {
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/presets.png`, (await win.webContents.capturePage()).toPNG());
    }

    // Another chat begins without; there the saved ones are changed.
    await js("[...document.querySelectorAll('#tab-chat button')].find((b) => b.textContent === 'New chat').click(); 0;");
    checks.newChatWithout = await js(shown) === 'None';
    await ask('And a year?', 'Two.');
    checks.nothingIsSentThen = same((await last('nodeChatStream')).args[1].messages.map((m) => m.role), ['user']);
    await pick('chat-instructions', 'Short');
    await js("document.getElementById('chat-instructions-edit').click(); 0;");
    await until('what they are', "document.getElementById('instructions-text')?.value === 'Be short.'");
    await write('Brief', 'Be brief.');
    await press('Save');
    await until('the new name', `!document.querySelector('.dialog') && ${shown} === 'Brief'`);
    checks.changedNotCopied = same(await names(), ['None', 'Brief', 'New…']);
    await js("[...document.querySelectorAll('.saved-open')].find((b) => b.textContent.includes('How long')).click(); 0;");
    await until('the older chat', `${shown}.endsWith('(only in this chat)')`);
    await ask('And on Mars?', 'Three.');
    checks.anOlderChatKeepsItsOwn = (await last('nodeChatStream')).args[1].messages[0].content === 'Be short.';

    // Without them from now on.
    await pick('chat-instructions', 'None');
    await ask('And on Venus?', 'Four.');
    checks.takenAway = (await last('nodeChatStream')).args[1].messages[0].role === 'user' && !(await js('window.__chatSaved()')).find((c) => c.title.includes('How long')).instructions;

    // Deleting: asked first.
    await pick('chat-instructions', 'Brief');
    for (const [answer, left] of [['Cancel', 1], ['Delete', 0]]) {
        await js("document.getElementById('chat-instructions-edit').click(); 0;");
        await until('the dialog', "document.getElementById('instructions-text')");
        await press('Delete…');
        await until('the question', "document.querySelector('.dialog h2').textContent === 'Delete “Brief”?'");
        await press(answer);
        await until('the list after it', `!document.querySelector('.dialog') && [...${menu}.options].filter((o) => o.textContent === 'Brief').length === ${left}`);
    }
    checks.theChatStillHasThem = await js(shown) === 'Brief (only in this chat)';

    // The organisation's model: no menu, and none of it is sent.
    await pick('chat-model', 'big-model');
    checks.onlyForThisComputer = await js(`!${menu}.checkVisibility()`);
    await js("[...document.querySelectorAll('#tab-chat button')].find((b) => b.textContent === 'New chat').click(); 0;");
    await ask('What did we sell?', 'Five.');
    checks.notSentToTheOrganisation = !JSON.stringify((await last('coordinatorChatStream')).args).includes('brief');

    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
