// =============================================================================
// FILE: launcher/test-e2e/chat-box.js
// PURPOSE:
//   Writing in the chat, in the real Launcher page, with a stand-in for the
//   main process (chat-stream-stub-preload.js). It checks that:
//     - the message box takes several lines and grows with them; Enter
//       sends, Shift+Enter does not;
//     - what a person types while an answer is written stays, also when they
//       look at another tab;
//     - "Try again" asks the same question again and replaces the answer,
//       also after a failure;
//     - "Edit" puts an earlier message back in the box, and sending it
//       replaces what came after it; Cancel changes nothing;
//     - the chat says where the words go, offers the Coordinator only where
//       there is one, and helps a person who has no model yet;
//     - a temperature is sent only when the person chose one;
//     - "Think first" is there for a model that can, as its maker set it, and
//       is sent only when the person changed it;
//     - an answer that takes long to begin says why;
//     - messages that are finished stay in place while others are written.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:chat-box   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, open, finish } = require('./screen');

const PRELOAD = 'chat-stream-stub-preload.js';
process.env.NT_TEST_STREAMS = JSON.stringify([['One.'], ['Two.'], ['Three.'], [], ['Four.'], ['Five.']]);

app.whenReady().then(async () => {
    const checks = {};
    process.env.NT_TEST_MODELS = JSON.stringify(['known.gguf', 'other.gguf']);
    const { win, js, until, violations } = await open(PRELOAD);
    const box = "document.getElementById('chat-input')";
    const type = (text) => js(`(() => { ${box}.value = ${JSON.stringify(text)}; ${box}.dispatchEvent(new Event('input')); })()`);
    const press = (more = {}) => js(`(() => { const e = new KeyboardEvent('keydown', ${JSON.stringify({ key: 'Enter', bubbles: true, cancelable: true, ...more })}); ${box}.dispatchEvent(e); return e.defaultPrevented; })()`);
    const said = () => js("[...document.querySelectorAll('.message')].map((m) => m.querySelector('.message-text').textContent)");
    const idle = "!document.getElementById('chat-send').disabled && document.getElementById('chat-send').style.display !== 'none'";
    // The buttons under message n that can be seen, and a click on one.
    const under = (n) => `[...document.querySelectorAll('.message')[${n}].querySelectorAll('.message-foot button')].filter((b) => b.style.display !== 'none')`;
    const buttonsOf = (n) => js(`${under(n)}.map((b) => b.textContent)`);
    const choose = (n, name) => js(`${under(n)}.find((b) => b.textContent === ${JSON.stringify(name)}).click(); 0;`);
    const sent = async () => (await js('window.__chatCalls()')).filter((c) => c.name === 'nodeChatStream').map((c) => c.args[1]);
    const answered = async (words, result = {}) => {
        await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
        await js(`window.__chatSend(9); window.__chatEnd(${JSON.stringify(result)}); 0;`);
        await until(`the answer ${words}`, `${idle} && [...document.querySelectorAll('.message-assistant .message-text')].pop().textContent.includes(${JSON.stringify(words)})`);
    };
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

    await until('the models', "document.getElementById('chat-model').options.length === 2");
    checks.modelsByName = same(await js("[...document.getElementById('chat-model').options].map((o) => o.textContent)"), ['💻 Known 4B (loaded)', '💻 other']);
    checks.greets = await js("/What would you like to know/.test(document.querySelector('.welcome-message').textContent)");
    checks.saysWhereWordsGo = await js("/stays here/.test(document.querySelector('.chat-where').textContent)");
    checks.readyToType = await js(`document.activeElement === ${box}`);

    // Several lines, and the keys.
    const oneLine = await js(`${box}.offsetHeight`);
    await type('first line');
    const shift = await press({ shiftKey: true });
    const composing = await press({ isComposing: true });
    checks.newLineAndComposingDontSend = !shift && !composing && same(await said(), []);
    await type('first line\nsecond line\nthird line\nfourth line');
    checks.boxGrows = await js(`${box}.offsetHeight`) > oneLine + 30;
    checks.enterSends = await press();
    await until('the message', "document.querySelector('.message-user')");
    checks.boxIsEmptyAgain = await js(`${box}.value === '' && ${box}.offsetHeight === ${oneLine}`);

    // Typing the next message while this one is answered.
    await type('next question');
    await js("switchTab('models'); switchTab('chat'); 0;");
    checks.typedTextStays = await js(`${box}.value === 'next question'`);
    await answered('One.', { speed: { tokens: 120, perSecond: 36.4 } });
    checks.typedTextStaysAfterTheAnswer = await js(`${box}.value === 'next question'`);
    checks.linesKept = await js("document.querySelector('.message-user .message-text').textContent === 'first line\\nsecond line\\nthird line\\nfourth line'");
    checks.saysWhoWroteIt = await js("document.querySelector('.message-assistant .message-by').textContent === 'Written on this computer by Known 4B'");
    checks.speedOnlyInAdvanced = await js(`(() => { const s = document.querySelector('.message-assistant .message-speed'); const simple = getComputedStyle(s).display;
        return s.textContent === '120 tokens, 36.4 per second' && document.body.classList.contains('view-simple') && simple === 'none'; })()`);
    checks.whatCanBeDone = same(await buttonsOf(0), ['Edit']) && same(await buttonsOf(1), ['Copy', 'Try again']);

    // The second question. What is finished stays where it is.
    await js("window.__one = document.querySelectorAll('.message')[1].querySelector('p'); 0;");
    await press();
    await answered('Two.');
    checks.finishedMessagesStay = await js("window.__one.isConnected && document.querySelectorAll('.message')[1].contains(window.__one)");
    checks.onlyTheLastCanBeTriedAgain = same(await buttonsOf(1), ['Copy']) && same(await buttonsOf(3), ['Copy', 'Try again']);

    // Try again: the same question, another answer.
    await choose(3, 'Try again');
    await answered('Three.');
    checks.triedAgain = same((await said()).slice(1), ['One.', 'next question', 'Three.']) && same((await sent())[2], (await sent())[1]);

    // A failure, then again. The error is not part of the conversation.
    await type('third question');
    await press();
    await answered('did not answer', { success: false, error: 'the engine ended' });
    checks.failureCanBeTriedAgain = same(await buttonsOf(5), ['Try again']);
    await choose(5, 'Try again');
    await answered('Four.');
    checks.errorsAreNotSent = same((await sent())[4].messages.map((m) => m.role), ['user', 'assistant', 'user', 'assistant', 'user']);

    // Edit: Cancel first, then for real.
    const editing = "document.querySelector('.chat-editing').style.display !== 'none'";
    await choose(2, 'Edit');
    checks.editFillsTheBox = await js(`${box}.value === 'next question' && ${editing} && document.activeElement === ${box}`);
    await js("document.querySelector('.chat-editing button').click(); 0;");
    checks.cancelChangesNothing = await js(`${box}.value === '' && !(${editing})`) && (await said()).length === 6;
    await choose(2, 'Edit');
    await type('better question');
    await press();
    await answered('Five.');
    checks.editReplacesWhatFollowed = same((await said()).slice(1), ['One.', 'better question', 'Five.']) && await js(`!(${editing})`);

    checks.noTemperatureUnlessChosen = (await sent()).every((b) => !('temperature' in b));
    await js("(() => { const own = document.getElementById('chat-temp-own'); own.click(); const s = document.getElementById('chat-temp'); s.value = '0.2'; s.dispatchEvent(new Event('input')); })()");
    await type('precise question');
    await press();
    await answered('', {});
    checks.chosenTemperatureIsSent = (await sent()).pop().temperature === 0.2;

    const think = "document.getElementById('chat-think')";
    checks.thinksAsItsMakerSet = await js(`${think}.checkVisibility() && ${think}.checked`) && (await sent()).every((b) => !('chat_template_kwargs' in b));
    await js(`${think}.click(); 0;`);
    await type('quick question');
    await press();
    await until('that it says why it takes longer', "/only once/.test([...document.querySelectorAll('.message-assistant')].pop().textContent)");
    await answered('', {});
    checks.notThinkingIsSent = same((await sent()).pop().chat_template_kwargs, { enable_thinking: false });
    const pick = (model) => js(`(() => { const m = document.getElementById('chat-model'); m.value = '${model}'; m.dispatchEvent(new Event('change')); return ${think}.checkVisibility(); })()`);
    checks.onlyWhereItCanBeSet = !(await pick('node:other.gguf')) && await pick('node:known.gguf') && !(await js(`${think}.checked`));

    await js("[...document.querySelectorAll('.chat-controls button')].find((b) => b.textContent === 'New chat').click(); 0;");
    checks.clearStartsAgain = same(await said(), []) && await js("!!document.querySelector('.welcome-message')");
    win.destroy();

    // A Launcher with a Coordinator: its models and its agents can answer too.
    process.env.NT_TEST_ORGANISATION = '["big-model","auto"]';
    process.env.NT_TEST_STREAMS = JSON.stringify([['From the ', '**organisation**', '.'], ['One ', 'two'], ['Again.']]);
    const second = await open(PRELOAD);
    await second.until('the Coordinator in the list', "document.getElementById('chat-model').options.length === 5");
    const at = "document.getElementById('chat-model')";
    checks.staysOnThisComputer = await second.js(`${at}.value.startsWith('node:')`);
    checks.offersTheOrganisationsModels = same(await second.js(`[...${at}.options].slice(2).map((o) => o.textContent)`),
        ["🏢 big-model (your organisation's default)", '🏢 Automatic', '🤖 Agents of your organisation']);
    // One of its models: written word by word, with Stop and another answer.
    const last = "[...document.querySelectorAll('.message-assistant')].pop()";
    const asked = async () => (await second.js('window.__chatCalls()')).filter((c) => c.name === 'coordinatorChatStream').map((c) => c.args[1]);
    const say = (text) => second.js(`(() => { ${box}.value = '${text}'; ${box}.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
    await second.js(`(() => { ${at}.value = 'org:'; ${at}.dispatchEvent(new Event('change')); })()`);
    await say('hi');
    await second.until('Stop', "document.getElementById('chat-stop').style.display === ''");
    await second.js('window.__chatSend(2); 0;');
    await second.until('the first words', `${last}?.querySelector('strong')`);
    checks.organisationWritesWordByWord = await second.js(`${last}.querySelector('.message-text').textContent.trim() === 'From the organisation'`);
    await second.js("window.__chatSend(1); window.__chatEnd({ by: { model: 'big-model', where: 'own_computers' } }); 0;");
    await second.until('who wrote it', `${last}.querySelector('.message-by').textContent`);
    checks.saysTheModelAndWhere = await second.js(`${last}.querySelector('.message-by').textContent`) === "Written by big-model on your organisation's computers";
    await second.js(`(() => { ${at}.value = 'org:auto'; ${at}.dispatchEvent(new Event('change')); })()`);
    await say('count');
    await second.until('Stop', "document.getElementById('chat-stop').style.display === ''");
    await second.js('window.__chatSend(1); 0;');
    await second.until('the first word', `${last}.querySelector('.message-text').textContent.includes('One')`);
    await second.js("document.getElementById('chat-stop').click(); 0;");
    await second.until('that it stopped', `${last}.querySelector('.message-note').textContent === 'Stopped'`);
    await second.js(`${last}.querySelector('.message-again').click(); 0;`);
    await second.until('Stop again', "document.getElementById('chat-stop').style.display === ''");
    await second.js('window.__chatSend(1); window.__chatEnd({}); 0;');
    await second.until('another answer', `${last}.querySelector('.message-text').textContent.includes('Again.')`);
    const bodies = await asked();
    checks.organisationIsAskedLikeThis = same(bodies[0], { model: '', messages: [{ role: 'user', content: 'hi' }] })
        && bodies[1].model === 'auto' && same(bodies[1].messages.map((m) => m.content), ['hi', 'From the **organisation**.', 'count']) && same(bodies[2], bodies[1]);
    // Its agents.
    await second.js("(() => { const s = document.getElementById('chat-model'); s.value = 'coordinator'; s.dispatchEvent(new Event('change')); })()");
    checks.saysWordsGoToTheCoordinator = await second.js("/goes there/.test(document.querySelector('.chat-where').textContent)");
    await second.js(`(() => { ${box}.value = 'hello'; ${box}.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
    await second.until("the agents' answer", `/Coordinator/.test(${last}.querySelector('.message-text strong')?.textContent)`);
    checks.agentsAnswer = await second.js(`${last}.querySelector('.message-by').textContent === 'Coordinator, track: rpc, intent: general'`);
    second.win.destroy();

    // Without a graphics card a new chat begins with the organisation (#938).
    process.env.NT_TEST_PROCESSOR_ONLY = '1';
    const weak = await open(PRELOAD);
    const menu = "document.getElementById('chat-model')";
    const places = "document.querySelector('.chat-where').textContent";
    await weak.until("the organisation's model", `${menu}.value === 'org:'`);
    checks.beginsWithTheOrganisation = await weak.js(`/no graphics card .* your organisation's model answers.*goes there/.test(${places})`);
    await weak.js(`(() => { ${menu}.value = [...${menu}.options].find((o) => o.value.startsWith('node:')).value; ${menu}.dispatchEvent(new Event('change')); })()`);
    await weak.js("[...document.querySelectorAll('button')].find((b) => b.textContent === 'New chat').click(); 0;");
    await weak.until('this computer, as the person chose', `/stays here/.test(${places})`);
    checks.staysWhereThePersonChose = await weak.js(`${menu}.value.startsWith('node:') && !/graphics card/.test(${places})`)
        && same((await weak.js('window.__chatCalls()')).filter((c) => c.name === 'newChatsHere').map((c) => c.args), [[true]]);
    weak.win.destroy();
    delete process.env.NT_TEST_PROCESSOR_ONLY;

    // No model and no Coordinator: the way to one, and nothing to send to.
    process.env.NT_TEST_ORGANISATION = '[]';
    process.env.NT_TEST_MODELS = '[]';
    const third = await open(PRELOAD);
    await third.until('that there is no model yet', "/no model on this computer yet/.test(document.querySelector('.welcome-message').textContent)");
    checks.nothingToSendTo = await third.js("document.getElementById('chat-send').disabled && document.getElementById('chat-model').textContent === 'No model yet'");
    await third.js("document.querySelector('.welcome-message button').click(); 0;");
    checks.theWayToAModel = await third.js("document.getElementById('tab-models').classList.contains('active')");

    checks.noCspViolation = [violations, second.violations, third.violations].every((v) => v.length === 0);
    finish(checks, { violations });
});
