// =============================================================================
// FILE: launcher/test-e2e/saved-chats.js
// PURPOSE:
//   The saved chats (page/saved-chats.js) in the real Launcher page, with a
//   stand-in for the main process (chat-stream-stub-preload.js). It checks:
//     - a chat is saved when it is sent and when it is answered, and its name
//       is what the person asked;
//     - opening one shows it with its answers, and going on adds to it;
//     - an earlier message that is changed replaces what followed;
//     - deleting one asks first, and an answer that is still being written
//       doesn't bring it back;
//     - the chat with the Coordinator's agent isn't saved on this computer;
//     - what the person sees when the NODE can't save or read them;
//     - names are shown as text, and the list can be hidden and searched.
//   Prints a JSON summary and exits 1 on any failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

const daysAgo = (n) => new Date(Date.now() - n * 86400000).toISOString();
const old = (n, title, days) => ({ id: `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`, title, own: true, created_at: daysAgo(days), changed_at: daysAgo(days),
    messages: [{ role: 'user', content: title, at: daysAgo(days) }, { role: 'assistant', content: '**Yes.**', reasoning: 'Let me see.', model: 'Known 4B', note: 'Stopped', tokens: 9, per_second: 20.5, at: daysAgo(days) }] });

process.env.NT_TEST_ENROLLED = '1';
process.env.NT_TEST_ORGANISATION = '["big-model"]';
process.env.NT_TEST_MODELS = JSON.stringify(['known.gguf']);
process.env.NT_TEST_STREAMS = JSON.stringify([['One.'], ['Two.'], ['Three.'], ['Four.'], ['Five.'], ['Six.'], ['Seven.']]);
process.env.NT_TEST_SAVED = JSON.stringify([old(1, 'A letter to <img src=x onerror="window.__hacked = 1">', 1), old(2, 'Plan a garden', 20)]);

app.whenReady().then(async () => {
    const checks = {};
    const { win, js, until, violations } = await open('chat-stream-stub-preload.js');
    const box = "document.getElementById('chat-input')";
    const names = () => js("[...document.querySelectorAll('.saved-open')].map((b) => b.textContent)");
    const said = () => js("[...document.querySelectorAll('.message')].map((m) => m.querySelector('.message-text').textContent.trim())");
    const store = () => js('window.__chatSaved()');
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const send = (text) => js(`(() => { ${box}.value = ${JSON.stringify(text)}; ${box}.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
    const answer = async (words) => {
        await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
        await js('window.__chatSend(9); window.__chatEnd({}); 0;');
        await until(`the answer ${words}`, `document.getElementById('chat-send').style.display !== 'none' && [...document.querySelectorAll('.message-assistant .message-text')].pop()?.textContent.includes('${words}')`);
    };
    const click = (name) => js(`[...document.querySelectorAll('#tab-chat button')].find((b) => b.textContent.includes(${JSON.stringify(name)})).click(); 0;`);
    const choose = (name) => js(`[...document.querySelectorAll('.dialog button')].find((b) => b.textContent === '${name}').click(); 0;`);
    const drop = (n) => js(`document.querySelectorAll('.saved-delete')[${n}].click(); 0;`);

    await until('the saved chats', "document.querySelectorAll('.saved-open').length === 2");
    checks.namesAreText = (await names())[0].includes('<img') && await js("!document.querySelector('.saved-list img') && !window.__hacked");
    checks.byDay = same(await js("[...document.querySelectorAll('.saved-list h3')].map((x) => x.textContent)"), ['Yesterday', 'The last 30 days']);

    // The question is there before the answer.
    await send('How long is a day on Mars?');
    await until('the question in the list', "document.querySelector('.saved-list li.open .saved-open')?.textContent === 'How long is a day on Mars?'");
    checks.savedBeforeTheAnswer = same((await store()).pop().messages.map((m) => m.role), ['user']);
    await answer('One.');
    await until('the answer in the store', 'window.__chatSaved().pop().messages.length === 2');
    const kept = (await store()).pop();
    checks.savedWithTheAnswer = kept.messages[1].content === 'One.' && kept.messages[1].model === 'Known 4B' && !Number.isNaN(Date.parse(kept.messages[1].at));

    // Another one, and back.
    await js("document.querySelectorAll('.saved-open')[2].click(); 0;");
    await until('the garden', "document.querySelectorAll('.message').length === 2 && document.querySelector('.message-user').textContent.includes('Plan a garden')");
    checks.shownAsItWas = await js("!!document.querySelector('.message-assistant strong') && document.querySelector('.message-assistant .message-note').textContent === 'Stopped' && document.querySelector('.message-thinking-text').textContent === 'Let me see.' && document.querySelector('.message-by').textContent.includes('Known 4B')");
    await send('And in winter?');
    await answer('Two.');
    await until('that it is the first in the list', "document.querySelector('.saved-open').textContent === 'Plan a garden'");
    const garden = (await store()).find((c) => c.title === 'Plan a garden');
    checks.goesOn = same(garden.messages.map((m) => m.content), ['Plan a garden', '**Yes.**', 'And in winter?', 'Two.']);
    checks.modelKnowsWhatWasSaid = (await js('window.__chatCalls()')).filter((c) => c.name === 'nodeChatStream').pop().args[1].messages.length === 3;

    // A message that is changed replaces what followed, there too.
    await js("[...document.querySelectorAll('.message')[2].querySelectorAll('button')].find((b) => b.textContent === 'Edit').click(); 0;");
    await send('And in spring?');
    await answer('Three.');
    await until('the change in the store', "window.__chatSaved().find((c) => c.title === 'Plan a garden').messages[3]?.content === 'Three.'");
    checks.changedThereToo = same((await store()).find((c) => c.title === 'Plan a garden').messages.map((m) => m.content), ['Plan a garden', '**Yes.**', 'And in spring?', 'Three.']);

    if (process.env.SHOTS) {
        await js('new Promise((r) => setTimeout(r, 400))');
        await win.webContents.capturePage();
        fs.writeFileSync(`${process.env.SHOTS}/saved-chats.png`, (await win.webContents.capturePage()).toPNG());
    }

    // Finding, and hiding the list.
    const find = (words) => js(`(() => { const s = document.querySelector('.saved-chats input'); s.value = '${words}'; s.dispatchEvent(new Event('input')); })()`);
    await find('MARS');
    checks.finds = same(await names(), ['How long is a day on Mars?']);
    await find('');
    await click('☰ Chats');
    await js("switchTab('models'); switchTab('chat'); 0;");
    checks.staysHidden = await js("!document.querySelector('.saved-chats').checkVisibility()");
    await click('☰ Chats');
    await until('the list again', "document.querySelectorAll('.saved-open').length === 3");

    // Deleting: asked first. An answer that is still being written ends.
    await send('One more thing');
    await until('the question in the store', "window.__chatSaved().find((c) => c.title === 'Plan a garden').messages.length === 5");
    await drop(0);
    await choose('Cancel');
    checks.cancelKeepsIt = (await store()).length === 3;
    await drop(0);
    await until('the question', "document.querySelector('.dialog')?.textContent.includes('Plan a garden')");
    await choose('Delete');
    await until('that it is gone', "document.querySelectorAll('.saved-open').length === 2 && !!document.querySelector('.welcome-message')");
    await until('the end of the answer', "!document.getElementById('chat-send').disabled");
    await js('new Promise((r) => setTimeout(r, 150))');
    checks.goneForGood = !(await store()).some((c) => c.title === 'Plan a garden') && same(await said(), []);

    // The Coordinator's agents: not saved here.
    const pick = (value) => js(`(() => { const s = document.getElementById('chat-model'); s.value = '${value}'; s.dispatchEvent(new Event('change')); })()`);
    await pick('coordinator');
    await send('What did we sell?');
    await until("the Coordinator's answer", "document.querySelector('.message-assistant strong')");
    checks.agentsChatsAreNotSavedHere = !JSON.stringify(await store()).includes('sell');
    await pick('node:known.gguf');
    await click('New chat');

    // The NODE can't save: said once, and the chat goes on.
    await js("window.__chatRefuse({ success: false, status: 503, data: { error: { message: 'the key can\\'t be read' } } }); 0;");
    await send('Are you there?');
    await until('why it is not saved', "/isn't saved: the key can't be read/.test(document.querySelector('.toasts').textContent)");
    await answer('Five.');
    checks.saidOnce = await js("document.querySelectorAll('.toasts > *').length") === 1;
    await js("switchTab('models'); switchTab('chat'); 0;");
    await until('why there is no list', "/the key can't be read/.test(document.querySelector('.saved-note.bad')?.textContent)");
    await js('window.__chatRefuse(null); 0;');
    await send('Again?');
    await answer('Six.');
    await until('all of it, saved late', "window.__chatSaved().find((c) => c.title === 'Are you there?')?.messages.length === 4");
    checks.savedWhenItCan = true;

    await click('Delete all chats…');
    await choose('Delete all');
    await until('that there is none', "document.querySelectorAll('.saved-open').length === 0 && document.querySelector('.saved-note')");
    checks.allGone = (await store()).length === 0;
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
