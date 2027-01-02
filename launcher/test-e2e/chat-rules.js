// =============================================================================
// FILE: launcher/test-e2e/chat-rules.js
// PURPOSE:
//   How long saved chats are kept, and who decides (#644), in the real
//   Launcher page with a stand-in for the main process
//   (chat-stream-stub-preload.js). It checks:
//     - alone, the person chooses the time in Settings, and is asked before
//       old chats are deleted; a chat can be kept nowhere, and the page says
//       so; several chats are deleted at once;
//     - in an organisation, the time is greyed out and the rule is told; a
//       chat that may not be deleted has no button for it, and before one is
//       deleted the page says whether the organisation keeps it;
//     - when the open chat was deleted meanwhile, the page says so once.
//   Prints a JSON summary and exits 1 on any failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

const at = (days) => new Date(Date.now() - days * 86400000).toISOString();
const chat = (n, title, how) => ({ id: `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`, title, own: how === 'yes', delete: how, created_at: at(n), changed_at: at(n), messages: [{ role: 'user', content: title, at: at(n) }] });

process.env.NT_TEST_MODELS = JSON.stringify(['known.gguf']);
process.env.NT_TEST_STREAMS = JSON.stringify([['One.'], ['Two.'], ['Three.']]);
process.env.NT_TEST_SAVED = JSON.stringify([chat(1, 'Mine', 'yes'), chat(2, 'Kept', 'kept'), chat(3, 'Fixed', 'no'), chat(4, 'Mine too', 'yes'), chat(5, 'Last', 'yes')]);

app.whenReady().then(async () => {
    const checks = {};
    const { win, js, until, violations } = await open('chat-stream-stub-preload.js');
    const show = (tab) => js(`switchTab('${tab}'); 0;`);
    const press = (name, where = '#tab-chat') => js(`[...document.querySelectorAll('${where} button')].find((b) => b.textContent.includes(${JSON.stringify(name)})).click(); 0;`);
    const names = () => js("[...document.querySelectorAll('.saved-open')].map((b) => b.textContent).join()");
    const dialog = (words) => until(`the question "${words}"`, `document.querySelector('.dialog')?.textContent.includes(${JSON.stringify(words)})`);
    const store = () => js('window.__chatSaved().map((c) => c.title).join()');
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await js('new Promise((r) => setTimeout(r, 400))');
        await win.webContents.capturePage();
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/${name}.png`, (await win.webContents.capturePage()).toPNG());
    };
    const send = (text) => js(`(() => { const b = document.getElementById('chat-input'); b.value = '${text}'; b.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
    const answered = async (words) => {
        await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
        await js('window.__chatSend(9); window.__chatEnd({}); 0;');
        await until(`the answer ${words}`, `[...document.querySelectorAll('.message-assistant .message-text')].pop()?.textContent.includes('${words}')`);
    };
    const pick = (value) => js(`(() => { const s = document.getElementById('chat-delete-days'); s.value = '${value}'; s.dispatchEvent(new Event('change')); })()`);
    const chosen = () => js("window.__chatCalls().filter((c) => c.name === 'nodePolicySet').map((c) => c.args[0].chat_delete_days).join()");

    // Alone: the person chooses.
    await show('privacy');
    await until('the choice of a time', "document.getElementById('chat-delete-days')");
    checks.neverAtFirst = await js("(() => { const s = document.getElementById('chat-delete-days'); return s.value === '0' && !s.disabled; })()");
    await pick(30);
    await dialog('older than 30 days are deleted');
    await press('Cancel', '.dialog');
    await until('that nothing was chosen', "document.getElementById('chat-delete-days').value === '0'");
    checks.askedFirst = (await chosen()) === '';
    await pick(30);
    await dialog('older than 30 days');
    await press('Delete them', '.dialog');
    await until('that it is saved', "window.__chatCalls().some((c) => c.name === 'nodePolicySet')");
    await until('the page as it is now', "document.getElementById('chat-delete-days')?.value === '30'");
    await pick(90); // longer deletes nothing: no question
    await until('the longer time', "window.__chatCalls().filter((c) => c.name === 'nodePolicySet').length === 2");
    checks.savedWhatWasChosen = (await chosen()) === '30,90';

    // A chat that is kept nowhere.
    await show('chat');
    await until('the saved chats', "document.querySelectorAll('.saved-open').length === 5");
    checks.noNoticeAtFirst = await js("!document.querySelector('.chat-unsaved').checkVisibility()");
    await press('New chat without saving');
    await until('what that means', "document.querySelector('.chat-unsaved').checkVisibility()");
    await picture('chat-without-saving');
    await send('A secret');
    await answered('One.');
    checks.keptNowhere = !(await store()).includes('A secret') && !(await names()).includes('A secret')
        && await js("!window.__chatCalls().some((c) => c.name === 'nodeConversationSave')");
    await press('New chat', '.chat-controls');
    checks.savedAgain = await js("!document.querySelector('.chat-unsaved').checkVisibility()");

    // Some of them at once, and one that can't be deleted.
    checks.noButtonForWhatStays = await js("[...document.querySelectorAll('.saved-list li')].filter((l) => !l.querySelector('.saved-delete')).map((l) => l.textContent).join()") === 'Fixed';
    await press('Choose some…');
    checks.nothingChosenYet = await js("document.querySelector('.saved-foot button').disabled && document.querySelectorAll('.saved-pick').length === 5 && document.querySelectorAll('.saved-pick')[2].disabled");
    await js("document.querySelectorAll('.saved-pick')[0].click(); document.querySelectorAll('.saved-pick')[1].click(); 0;");
    await picture('chats-chosen');
    await press('Delete 2 chats…');
    await dialog('One chat is deleted from this computer for good. One chat leaves your list. Your organisation keeps it');
    await press('Delete', '.dialog');
    await until('that they are gone', "document.querySelectorAll('.saved-open').length === 3 && !document.querySelector('.saved-pick')");
    checks.onlyTheChosen = (await names()) === 'Fixed,Mine too,Last' && await js("/One chat is off your list/.test(document.querySelector('.toasts').textContent)");

    // It was deleted meanwhile, by the rule or in another window.
    await js("[...document.querySelectorAll('.saved-open')][2].click(); 0;");
    await until('the chat', "document.querySelector('.message-user')?.textContent.includes('Last')");
    await js('window.__chatLost(window.__chatSaved().find((c) => c.title === "Last").id); 0;');
    await send('Still there?');
    await until('that it is said', "/deleted from this computer meanwhile/.test(document.querySelector('.toasts').textContent)");
    await answered('Two.');
    checks.saidOnce = await js("[...document.querySelectorAll('.toast')].filter((t) => /meanwhile/.test(t.textContent)).length") === 1 && !(await names()).includes('Last');

    // In an organisation: its rule.
    await js("window.__chatPolicy({ enrolled: true, chats: { delete_days: 90, set_by_organisation: true, unsaved_allowed: false }, organisation: { chats: { keep_days: 365, delete_days: 0, people_delete: 'list', unrecorded: false, hold: false } } }); 0;");
    await show('privacy');
    await until("the organisation's rule", "document.getElementById('chat-delete-days')?.disabled");
    checks.greyedOut = await js("document.getElementById('chat-delete-days').selectedOptions[0].textContent === 'Set by your organisation' && /kept for at least 1 year/.test(document.getElementById('chat-delete-days').closest('.row').textContent)");
    await picture('chat-time-organisation');
    await show('chat');
    await until('the rule beside the chat', "/Set by your organisation: Chats are kept for at least 1 year/.test(document.querySelector('.saved-foot')?.textContent)");
    checks.noChatWithoutSaving = await js("![...document.querySelectorAll('.saved-chats button')].find((b) => b.textContent.includes('without saving')).checkVisibility()");
    await press('Delete all chats…');
    await dialog("One chat stays: your organisation doesn't allow deleting it.");
    await press('Delete all', '.dialog');
    await until('that only one is left', "document.querySelectorAll('.saved-open').length === 1");
    checks.onlyWhatMay = (await store()) === 'Fixed';
    await until('that there is nothing left to delete', "!document.querySelector('.saved-foot button')");

    // How long a model stays loaded (#173): the person's own choice, also here.
    await show('model-settings');
    const row = "[...document.querySelectorAll('.row')].find((r) => r.textContent.includes('Stop a model that nobody uses'))";
    await until('the times', `${row}?.querySelectorAll('input').length === 5`);
    checks.anHourAtFirst = await js(`${row}.querySelector('input:checked').parentElement.textContent === '1 hour'`);
    await picture('model-stays-loaded');
    await js(`[...${row}.querySelectorAll('label')].find((l) => l.textContent === 'Never').click(); 0;`);
    await until('that it is sent', "window.__chatCalls().filter((c) => c.name === 'nodePolicySet').length === 3");
    checks.savedHowLong = await js("JSON.stringify(window.__chatCalls().filter((c) => c.name === 'nodePolicySet').pop().args[0])") === '{"unload_after_minutes":0}';
    // How hot the graphics card may get (#173).
    const heat = "[...document.querySelectorAll('.row')].find((r) => r.textContent.includes('Highest temperature of the graphics card'))";
    checks.heatAtFirst = await js(`${heat}.querySelector('input:checked').parentElement.textContent === '85 °C'`);
    await js(`[...${heat}.querySelectorAll('label')].find((l) => l.textContent === '75 °C').click(); 0;`);
    await until('that the temperature is sent', "window.__chatCalls().filter((c) => c.name === 'nodePolicySet').length === 4");
    checks.savedHeat = await js("JSON.stringify(window.__chatCalls().filter((c) => c.name === 'nodePolicySet').pop().args[0])") === '{"temperature_limit":75}';
    checks.staysAwakeAtFirst = await js("document.getElementById('stay-awake').checked");
    await js("document.getElementById('stay-awake').click(); 0;");
    await until('that this is sent too', "window.__chatCalls().filter((c) => c.name === 'nodePolicySet').length === 5");
    checks.savedMaySleep = await js("JSON.stringify(window.__chatCalls().filter((c) => c.name === 'nodePolicySet').pop().args[0])") === '{"stay_awake":false}';
    // Whether it answers other people of the organisation (#611): their choice, and what it does now.
    checks.answersOthers = await js("document.getElementById('answer-others').checked && /ready for a question\\. Answered since the NODE started: 12\\./.test(document.getElementById('answer-others').closest('.row').textContent)");
    await js("document.getElementById('answer-others').scrollIntoView(); 0;");
    await picture('answers-others');
    // After how long nobody is at the computer (#173): a line of its own, only here.
    const away = "[...document.querySelectorAll('.row')].find((r) => r.textContent.includes('Nobody is here after'))";
    checks.awayAtFirst = await js(`${away}.querySelector('input:checked').parentElement.textContent === '15 minutes'`);
    await js(`[...${away}.querySelectorAll('label')].find((l) => l.textContent === '1 hour').click(); 0;`);
    await until('that this time is sent', "window.__chatCalls().filter((c) => c.name === 'nodePolicySet').length === 6");
    checks.savedAway = await js("JSON.stringify(window.__chatCalls().filter((c) => c.name === 'nodePolicySet').pop().args[0])") === '{"away_after_minutes":60}';
    await js("document.getElementById('answer-others').click(); 0;");
    await until('that this is sent as well', "window.__chatCalls().filter((c) => c.name === 'nodePolicySet').length === 7");
    checks.savedAnswersNobody = await js("JSON.stringify(window.__chatCalls().filter((c) => c.name === 'nodePolicySet').pop().args[0])") === '{"answer_others":false}';

    // Nothing is offered while the NODE doesn't say what is allowed.
    await js('window.__chatPolicy({ chats: undefined }); 0;');
    await show('privacy');
    await until('that it is not known', "/can't be shown now/.test(document.querySelector('.tab-content.active').textContent)");
    checks.unknownOffersNothing = await js("!document.getElementById('chat-delete-days')");
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
