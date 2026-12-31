// =============================================================================
// FILE: launcher/test-e2e/organisation-chats.js
// PURPOSE:
//   Chats that somebody who is signed in has with their organisation (#620,
//   page/organisation-chats.js), in the real Launcher page with a stand-in for
//   the main process (chat-stream-stub-preload.js). It checks that:
//     - the list has a part for this computer and one for the organisation;
//     - a chat that is kept there opens, says how its answers ended, and goes
//       on where it was: with the organisation's model, after its last answer;
//     - what is found and what is deleted is asked at the organisation, with
//       its own rule in the question;
//     - a chat that began on this computer goes there only after a yes, and a
//       no sends nothing and keeps what was typed;
//     - the other way round it goes on here, and is saved here;
//     - another workspace is asked for its models;
//     - nothing that comes from elsewhere is read as HTML.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:organisation-chats   (needs a display). SHOTS=/a/folder
//   keeps pictures.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

const EVIL = '<img src=x onerror="document.title=1">';
const ONE = 'cnv_1';
const at = new Date().toISOString();
const kept = [
    { id: ONE, workspace: 'wsp_home', title: `Plan ${EVIL}`, changed_at: at, agents: false, messages: [
        { role: 'user', content: 'Make a plan', number: 1, state: 'complete', created_at: at, files: ['notes.pdf'] },
        { role: 'assistant', content: 'The **plan**.', number: 2, state: 'complete', created_at: at, model: 'big-model', sources: [{ name: 'Rules.docx' }, { name: 'Rules.docx' }] },
        { role: 'user', content: 'Shorter', number: 3, state: 'complete', created_at: at },
        { role: 'assistant', content: 'Short', number: 4, state: 'stopped', created_at: at, model: 'big-model' }] },
    { id: 'cnv_2', workspace: 'wsp_home', title: 'With the agents', changed_at: '2026-01-02T10:00:00Z', agents: true, messages: [] },
];

app.whenReady().then(async () => {
    const checks = {};
    Object.assign(process.env, {
        NT_TEST_MODELS: '["known.gguf"]', NT_TEST_ORGANISATION: '["big-model","auto"]', NT_TEST_KEPT: JSON.stringify(kept),
        NT_TEST_STREAMS: JSON.stringify([['Here.'], ['Five.'], ['Again.'], ['There.'], ['Home again.'], ['Done.']]),
    });
    const p = await open('chat-stream-stub-preload.js');
    const { js, until } = p;
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await js('new Promise((r) => setTimeout(r, 400))');
        await p.win.webContents.capturePage();
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/${name}.png`, (await p.win.webContents.capturePage()).toPNG());
    };
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const box = "document.getElementById('chat-input')";
    const menu = "document.getElementById('chat-model')";
    const theirs = "document.querySelector('.chat-lists aside:last-child')";
    const click = (selector, words) => js(`[...document.querySelectorAll(${JSON.stringify(selector)})].find((b) => b.checkVisibility() && b.textContent.trim().startsWith(${JSON.stringify(words)})).click(); 0;`);
    const choose = (value) => js(`(() => { ${menu}.value = ${JSON.stringify(value)}; ${menu}.dispatchEvent(new Event('change')); })()`);
    const say = (text) => js(`(() => { ${box}.value = ${JSON.stringify(text)}; ${box}.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
    const calls = async (name) => (await js('window.__chatCalls()')).filter((c) => c.name === name).map((c) => c.args);
    const answered = async (words, result = {}) => {
        await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
        await js(`window.__chatSend(9); window.__chatEnd(${JSON.stringify(result)}); 0;`);
        await until(`the answer ${words}`, `document.getElementById('chat-stop').style.display === 'none' && [...document.querySelectorAll('.message-assistant .message-text')].pop().textContent.includes(${JSON.stringify(words)})`);
    };
    const said = () => js("[...document.querySelectorAll('.message .message-text')].map((m) => m.textContent)");
    const notes = () => js("[...document.querySelectorAll('.message .message-note')].map((m) => m.textContent)");
    const lastAsked = async () => (await calls('coordinatorChatStream')).pop()[1];

    // A chat on this computer first.
    await until('both parts', "document.querySelector('.chat-places')?.checkVisibility()");
    checks.beginsHere = await js(`${menu}.value === 'node:known.gguf' && document.querySelector('.chat-places button').getAttribute('aria-pressed') === 'true' && !${theirs}.checkVisibility()`);
    checks.noWorkspaceForThisComputer = await js("!document.getElementById('chat-workspace').checkVisibility()");
    await say('A private thought');
    await answered('Here.');

    // The organisation's part.
    await click('.chat-places button', 'Organisation');
    await until('its chats', `${theirs}.querySelectorAll('li').length === 2`);
    checks.titlesAreText = await js(`${theirs}.querySelector('.saved-open').textContent === ${JSON.stringify(kept[0].title)} && !document.querySelector('.chat-lists img')`);
    checks.whatMayNotBeDeletedHasNoButton = await js(`[...${theirs}.querySelectorAll('li')].map((l) => !!l.querySelector('.saved-delete')).join() === 'true,false'`);
    await click('.saved-open', 'Plan');
    await until('the chat', "document.querySelectorAll('.message').length === 4");
    checks.howItWas = same(await notes(), ['With: notes.pdf', 'From: Rules.docx', '', 'Stopped']) && await js("!!document.querySelector('.message-text strong')");
    checks.goesOnThere = await js(`${menu}.value === 'org:'`);
    checks.saysWho = await js("document.querySelector('.message-by').textContent === 'Written by big-model through your Coordinator'");
    await picture('organisation-chat');
    await say('And then?');
    await answered('Five.', { by: { model: 'big-model', where: 'own_computers' }, chat: { id: ONE, workspace: 'wsp_home', brought: 0, question: 5, answer: 6, kept: false } });
    const body = await lastAsked();
    checks.sendsWhereItGoesOn = same(body.chat.id, ONE) && same(body.messages.map((m) => m.number), [1, 2, 3, 4, undefined]) && body.model === '';
    checks.saysWhatWasNotStored = (await notes()).pop().includes("couldn't store");
    await click('.message-again', 'Try again');
    await answered('Again.', { chat: { id: ONE, workspace: 'wsp_home', brought: 0, question: 5, answer: 7, kept: true } });
    checks.againHasItsNumber = (await lastAsked()).messages.pop().number === 5;

    // Looking for one, and deleting it with the organisation's rule.
    const search = `${theirs}.querySelector('input')`;
    await js(`${search}.value = 'Shorter'; ${search}.dispatchEvent(new Event('input')); 0;`);
    await until('what was found', `${theirs}.querySelectorAll('li').length === 1 && ${theirs}.querySelector('small')`);
    checks.asksTheOrganisation = same(await calls('organisationChatsSearch'), [['Shorter']]);
    await js(`${theirs}.querySelector('.saved-delete').click(); 0;`);
    await until('the question', "document.querySelector('.dialog')");
    checks.saysWhatStaysThere = await js("document.querySelector('.dialog').textContent.includes('Your organisation keeps it until 90 days after its last message.')");
    await click('.dialog button', 'Delete');
    await until('an empty chat', "!document.querySelector('.message')");
    checks.deletes = same(await calls('organisationChatDelete'), [[ONE]]);

    // The chat of this computer, at the organisation: only after a yes.
    await click('.chat-places button', 'This computer');
    await click('.saved-open', 'A private thought');
    await until('the chat', "document.querySelectorAll('.message').length === 2");
    checks.goesOnHere = await js(`${menu}.value === 'node:known.gguf'`);
    await choose('org:auto');
    checks.workspaceToChoose = same(await js("[...document.getElementById('chat-workspace').options].map((o) => o.textContent)"), ['Home', 'Lab <b>1</b>']) && await js("document.getElementById('chat-workspace').checkVisibility()");
    const before = (await calls('coordinatorChatStream')).length;
    await say('Go on');
    await until('the question', "document.querySelector('.dialog')");
    await picture('organisation-chat-question');
    await click('.dialog button', 'Cancel');
    await until('no question', "!document.querySelector('.dialog')");
    checks.aNoSendsNothing = (await calls('coordinatorChatStream')).length === before && (await said()).length === 2 && await js(`${box}.value === 'Go on'`);
    await js("document.getElementById('chat-send').click(); 0;");
    await until('the question', "document.querySelector('.dialog')");
    await click('.dialog button', 'Send it there');
    await answered('There.', { chat: { id: 'cnv_3', workspace: 'wsp_home', brought: 2, question: 3, answer: 4, kept: true } });
    const brought = (await lastAsked()).chat;
    checks.aYesSendsAll = same([brought.id, brought.workspace, brought.title], ['', 'wsp_home', 'A private thought']) && (await lastAsked()).messages.length === 3;
    checks.theOneHereStaysAsItWas = await js("window.__chatSaved().map((c) => c.messages.length).join() === '2'");

    // And back: a copy goes on here.
    await choose('node:known.gguf');
    await say('Alone again');
    await answered('Home again.');
    const local = (await calls('nodeChatStream')).pop()[1].messages;
    checks.goesOnHereWithEverything = local.length === 5 && local.every((m) => Object.keys(m).join() === 'role,content');
    await until('both here', "window.__chatSaved().map((c) => c.messages.length).sort().join() === '2,6'");

    // Another workspace: its models, and a new chat there.
    await choose('org:');
    await click('.chat-controls button', 'New chat');
    await js("(() => { const s = document.getElementById('chat-workspace'); s.value = 'wsp_lab'; s.dispatchEvent(new Event('change')); })()");
    await until('its models', "window.__chatCalls().filter((c) => c.name === 'coordinatorModels').pop().args[0] === 'wsp_lab'");
    await choose('coordinator');
    await say('Do it');
    await answered('Done.', { by: { agents: true }, chat: { id: 'cnv_4', workspace: 'wsp_lab', question: 1, answer: 2, kept: true } });
    checks.agentsInTheWorkspace = same([(await lastAsked()).agents, (await lastAsked()).chat.workspace], [true, 'wsp_lab']) && await js("[...document.querySelectorAll('.message-by')].pop().textContent === 'Written by the agents of your organisation'");

    checks.nothingRuns = await js("document.title !== '1'");
    checks.noCspViolation = p.violations.length === 0;
    finish(checks, { violations: p.violations });
});
