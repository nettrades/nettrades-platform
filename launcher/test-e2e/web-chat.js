// =============================================================================
// FILE: launcher/test-e2e/web-chat.js
// PURPOSE:
//   The Coordinator's web chat (deploy/docker/nettrades-ui) in a real browser
//   window, with a stand-in for the app behind it (web-app.js) whose answers
//   the test writes piece by piece. It checks that:
//     - the menu has the models the administrator allows, with the one that
//       answers by default first, and a choice is kept;
//     - an answer appears as it is written, with its formatting, and says
//       which model wrote it;
//     - the page says why there is no answer, or why it stopped, and asks
//       again when the person wants it;
//     - the whole conversation is sent each time, with its files;
//     - what a model or a person wrote is shown as text, and the page works
//       under the app's policy and asks nothing of another site;
//     - who isn't signed in is asked to.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:web-chat   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const OWN = 'acme-assistant@v3';
let models; // what the app answers to /ui/models: [body, status]

// Every question that arrived and has not been answered yet.
const questions = [];
let arrived = () => {};

/** The next question, with the ways to answer it. */
async function question() {
    while (!questions.length) await new Promise((r) => { arrived = r; });
    return questions.shift();
}

function answer({ method, pathname, body, json, stream, res }) {
    if (pathname === '/ui/health') return json({ status: 'ok' });
    if (pathname === '/ui/models') return json(...models);
    if (pathname === '/ui/attachments/extract') return /name="broken/.test(body) ? json({ text: '', error: 'this PDF is damaged' }) : /name="scan/.test(body) ? json({ text: '[Page 1]\nA plan', note: 'no text on page 2' }) : json({ text: 'The code word is heron.' });
    if (method !== 'POST' || pathname !== '/ui/chat') return false;
    const write = (piece) => (res.headersSent ? res : stream()).write(`data: ${JSON.stringify(piece)}\n\n`);
    const say = (delta, more) => write({ model: OWN, choices: [{ delta: typeof delta === 'string' ? { content: delta } : delta }], ...more });
    questions.push({
        asked: JSON.parse(body),
        write,
        say,
        end: () => res.end('data: [DONE]\n\n'),
        whole(text) { say(text); this.end(); },
        breakOff: () => res.destroy(),
        refuse: (status, data) => json(data, status),
        gone: new Promise((r) => { res.on('close', r); }),
    });
    arrived();
    return undefined;
}

app.whenReady().then(async () => {
    const { base, asked } = await webApp({ '/': ['index.html', { version: '9.9', user_name: `Ada ${EVIL}`, is_admin: 'yes' }] }, answer);
    const checks = {};
    const elsewhere = [];
    const prepare = (win) => win.webContents.session.webRequest.onBeforeRequest((d, go) => {
        if (!d.url.startsWith(`${base}/`) && !/^(data|blob|devtools):/.test(d.url)) elsewhere.push(d.url);
        go({});
    });
    models = [{ default_model: OWN, data: [{ id: OWN }, { id: 'auto' }, { id: `big ${EVIL}` }] }];
    const p = await visit(`${base}/`, { prepare });

    const text = (code) => p.js(`${code}?.textContent ?? null`);
    const last = (what) => `[...document.querySelectorAll('.message.assistant')].at(-1)?.querySelector('${what}')`;
    const note = last('.note');
    const box = "document.getElementById('message-input')";
    const menu = "document.getElementById('model-select')";
    const press = (what) => p.js(`${what}.click(); 0;`);
    const send = "document.getElementById('send-btn')";
    const finished = (more = 'true') => p.until('the end of the answer', `${send}.title === 'Send' && ${more}`);
    const type = (words, key = {}) => p.js(`${box}.value = ${JSON.stringify(words)}; ${box}.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true, ...${JSON.stringify(key)} })); 0;`);
    const ask = async (words) => { await type(words); return question(); };
    const harmless = "document.title !== 'owned' && !document.querySelector('main img, main script, aside img')";
    const listsRead = () => asked.filter((a) => a === 'GET /ui/models').length;

    // Who can answer.
    await p.until('the models', `${menu}.options.length > 0`);
    checks.theDefaultIsFirst = await p.js(`[...${menu}.options].map((o) => o.text).join('|')`) === `${OWN} (default)|⚡ Automatic|big ${EVIL}|🤖 Agents`
        && await p.js(`${menu}.value === ''`);
    checks.whoIsLoggedIn = await p.js("document.querySelector('.user-name').textContent.startsWith('Ada <img') && [...document.querySelectorAll('.user-menu-dropdown a')].map((a) => a.textContent).join() === 'Admin console,Sign out'");
    checks.version = await text("document.getElementById('version-text')") === 'v9.9';
    await press("document.querySelector('.chip')");
    checks.suggestionFillsTheBox = await p.js(`${box}.value === 'Summarise the current GPU cluster status'`);

    // An answer from the default model, as it is written.
    await type('こ', { isComposing: true });
    let q = await ask(`What is ${EVIL}?`);
    checks.nothingChosenNamesNoModel = JSON.stringify(q.asked) === JSON.stringify({ messages: [{ role: 'user', content: `What is ${EVIL}?` }] });
    checks.dotsWhileItWaits = await p.js(`!!${last('.typing')} && ${send}.title === 'Stop'`);
    q.say({ reasoning_content: 'Let me see.' });
    await p.until('that the model thinks', `${last('.thinking')}?.textContent === 'Thinking…'`);
    q.say('The **first** words');
    await p.until('the first words, before the answer has ended', `${last('strong')}?.textContent === 'first'`);
    q.say(` ${EVIL}\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n[a link](javascript:document.title='owned') ![a picture](http://pictures.example/x.png)`);
    q.write({ model: OWN, choices: [], usage: { prompt_tokens: 5, completion_tokens: 12, total_tokens: 17 } });
    q.end();
    await finished();
    checks.whoWroteIt = /^acme-assistant@v3 · 12 tokens · \d+\.\d s$/.test(await text(last('.message-meta')));
    checks.whatItThought = await text(last('details')) === 'ReasoningLet me see.';
    checks.answerIsText = await p.js(`${harmless} && ${last('.content')}.textContent.includes(${JSON.stringify(EVIL)})`);
    checks.formulasCanBeDrawn = await p.js("(() => { const el = document.createElement('div'); el.className = 'md'; document.body.append(el); Markdown.show(el, '$$\\\\frac{1}{2}$$'); const drawn = !!el.querySelector('.md-math.drawn mfrac'); return document.fonts.load('16px Formulas').then((f) => { el.remove(); return drawn && f.length === 1; }); })()");
    checks.answerIsFormatted = await p.js("document.querySelectorAll('.message.assistant td').length === 2");
    checks.onlyWebLinks = await p.js("[...document.querySelectorAll('.message.assistant a')].map((a) => a.href).join() === 'http://pictures.example/x.png'");
    checks.questionIsText = await text("document.querySelector('.message.user .content')") === `What is ${EVIL}?`;
    checks.conversationIsListed = await p.js("document.querySelector('.conv-item.active').textContent.startsWith('What is <img')");

    // A model that the administrator doesn't offer any more.
    await p.js(`${menu}.value = ${JSON.stringify(`model:big ${EVIL}`)}; ${menu}.dispatchEvent(new Event('change')); 0;`);
    q = await ask('Hello');
    checks.theChosenModelIsAsked = q.asked.model === `big ${EVIL}` && q.asked.messages.map((m) => m.role).join() === 'user,assistant,user';
    models = [{ default_model: OWN, data: [{ id: OWN }] }];
    const before = listsRead();
    q.refuse(403, { error: { message: 'Ask for another one, or leave the model out.', code: 'model_not_allowed' } });
    await finished(`${note}?.textContent.startsWith("No answer: this model isn't offered any more. The menu at the top")`);
    await p.until('the new list', `${menu}.options.length === 2 && ${menu}.value === ''`);
    checks.aRefusalReadsTheListAgain = listsRead() === before + 1;

    // What failed can be asked again, and is never sent to a model.
    await press(`${note}.querySelector('button')`);
    q = await question();
    checks.askedAgain = q.asked.model === undefined && q.asked.messages.length === 3;
    q.refuse(503, { error: { message: `no NODE serves ${EVIL}`, type: 'no_placement' } });
    await finished(`${note}?.textContent.startsWith("No answer: nothing can answer right now (no NODE serves <img")`);
    checks.whyIsText = await p.js(harmless) && (await text(note)).endsWith('). If it stays like this, your administrator can help. Try again');
    // An RPC cluster that is away says itself when to ask again.
    await press(`${note}.querySelector('button')`);
    q = await question();
    const away = "The model 'big' can't answer now: the computers that run it together are loading it. Please try again in about 30 seconds.";
    q.refuse(503, { error: { message: away, type: 'no_placement', code: 'cluster_recovering' } });
    await finished();
    checks.aClusterThatIsAway = await text(note) === `No answer: ${away} Try again`;
    q = await ask('Are you there?');
    checks.twoQuestionsAreSentAsOne = JSON.stringify(q.asked.messages.at(-1)) === JSON.stringify({ role: 'user', content: 'Hello\n\nAre you there?' });
    checks.onlyTheLastCanBeAskedAgain = await p.js("document.querySelectorAll('.note button').length === 0");

    // An answer that stops half way: an error, a lost connection, the person.
    q.say('It is');
    q.write({ error: { message: 'the engine failed' } });
    q.end();
    await finished();
    checks.anErrorInTheMiddle = await text(last('.content')) === 'It is' && (await text(note)).trim() === 'The answer stopped: the engine failed.';
    q = await ask('Go on');
    q.say('It was');
    await p.until('its first words', `${last('.content')}?.textContent === 'It was'`);
    q.breakOff();
    await finished();
    checks.aLostConnection = await text(last('.content')) === 'It was' && (await text(note)).trim() === 'The answer stopped: the connection was lost.';
    q = await ask('Go on');
    q.say('It will be');
    await p.until('its first words', `${last('.content')}?.textContent === 'It will be'`);
    await press(send);
    await q.gone;
    await finished();
    checks.stopped = await text(last('.content')) === 'It will be' && (await text(note)).trim() === 'Stopped';
    await press(`${last('[title=Regenerate]')}`);
    q = await question();
    checks.regenerated = q.asked.messages.at(-1).content === 'Go on';
    q.say({ content: 'As long as' }, { choices: [{ delta: { content: 'As long as' }, finish_reason: 'length' }] });
    q.end();
    await finished();
    checks.cutOff = (await text(note)).startsWith('The answer is cut off here');

    // Files: the model gets them with every later question too. The browser keeps only their names.
    await press("document.getElementById('new-chat')");
    checks.newChatIsEmpty = await p.js("!document.querySelector('.message') && !!document.querySelector('#chat-scroll .empty-state') && document.querySelectorAll('.conv-item').length === 2");
    const attach = (...files) => p.js(`(() => {
        const input = document.getElementById('file-input');
        const all = new DataTransfer();
        for (const [name, type] of ${JSON.stringify(files)}) all.items.add(new File(['abc'], name, { type }));
        input.files = all.files;
        input.dispatchEvent(new Event('change'));
    })(); 0;`);
    const hint = "document.getElementById('input-hint')";
    await attach(['plan.pdf', 'application/pdf'], ['bird.png', 'image/png']);
    await p.until('both files', "document.querySelectorAll('.attachment-chip').length === 2");
    await attach(['broken.pdf', 'application/pdf']);
    await p.until('why it cannot be used', `${hint}.textContent === "broken.pdf can't be used: this PDF is damaged"`);
    await attach(['song.mp3', 'audio/mpeg']);
    await p.until('why it cannot be used', `${hint}.textContent === "song.mp3 can't be used: only pictures, PDF, office documents and text files"`);
    await attach(['scan.docx', 'application/msword'], ['broken.xlsx', '']);
    await p.until('what is missing in it', `${hint}.textContent === "scan.docx: no text on page 2. broken.xlsx can't be used: this PDF is damaged"`);
    await press("document.querySelectorAll('.attachment-chip button')[2]");
    q = await ask('What is it?');
    const sent = [{ type: 'text', text: 'What is it?' }, { type: 'text', text: 'File: plan.pdf\nThe code word is heron.' }, { type: 'image_url', image_url: { url: 'data:image/png;base64,YWJj' } }];
    checks.filesAreSent = JSON.stringify(q.asked.messages) === JSON.stringify([{ role: 'user', content: sent }]);
    q.whole('A plan.');
    await finished();
    q = await ask('And the code word?');
    checks.filesAreSentAgain = q.asked.messages.length === 3 && JSON.stringify(q.asked.messages[0].content) === JSON.stringify(sent);

    // Another conversation, while the answer is written.
    await press("document.querySelectorAll('.conv-item')[1]");
    checks.anotherConversationIsFree = await p.js(`${send}.title === 'Send' && !document.querySelector('.typing')`);
    q.whole('Heron.');
    await p.until('the answer to be kept', "localStorage.getItem('nettrades-conv').includes('Heron.')");
    await press("document.querySelectorAll('.conv-item')[0]");
    checks.theAnswerIsThere = await text(last('.content')) === 'Heron.';
    checks.onlyNamesAreKept = await p.js("(() => { const kept = localStorage.getItem('nettrades-conv'); return kept.includes('plan.pdf') && !kept.includes('code word is') && !kept.includes('YWJj'); })()");

    // The agents, and an answer that never came because the page was closed.
    await p.js(`${menu}.value = 'agents'; ${menu}.dispatchEvent(new Event('change')); 0;`);
    q = await ask('Plan my day');
    checks.theAgentsAreAsked = q.asked.agents === true && q.asked.model === undefined;
    q.write({ choices: [{ delta: { content: 'Done.' } }] });
    q.end();
    await finished();
    checks.theAgentsWroteIt = (await text(last('.message-meta'))).startsWith('Agents · ');
    await ask('And tomorrow');
    await p.win.loadURL(`${base}/`);
    await p.until('the conversation again', "document.querySelectorAll('.message').length === 8");
    checks.theChoiceIsKept = await p.js(`${menu}.value === 'agents'`);
    checks.anUnfinishedAnswerIsNamed = (await text(note)).startsWith('No answer: this page was closed.');
    await p.js(`${menu}.value = ''; ${menu}.dispatchEvent(new Event('change')); 0;`);

    const saved = new Promise((r) => { p.win.webContents.session.once('will-download', (event, item) => { r(item.getFilename()); event.preventDefault(); }); });
    await p.click("document.getElementById('export-chat')");
    checks.chatCanBeSaved = /^nettrades-chat-\d+\.md$/.test(await saved);

    // Signed out meanwhile, and nobody signed in when the page opens.
    q = await ask('Still here?');
    q.refuse(401, { detail: 'Authentication required' });
    await finished();
    checks.loggedOut = (await text(note)).trim() === 'No answer: you are not signed in any more. Sign in' && await p.js(`${note}.querySelector('a').getAttribute('href') === '/auth/login?next=/chat'`);
    models = [{ detail: 'Authentication required' }, 401];
    await press("document.getElementById('new-chat')");
    await p.win.loadURL(`${base}/`);
    await p.until('the way to sign in', "document.querySelector('.empty-state .login-link')?.textContent === 'Sign in to chat'");
    checks.nothingToTypeInto = await p.js(`${box}.disabled && ${send}.disabled && ${menu}.hidden`);

    checks.pageFollowsThePolicy = p.violations.length === 0;
    checks.nothingFromElsewhere = elsewhere.length === 0;
    finish(checks, { violations: p.violations, elsewhere });
});
