// =============================================================================
// FILE: launcher/test-e2e/web-conversations.js
// PURPOSE:
//   The conversations of the Coordinator's web chat (#643) in a real browser
//   window, with a stand-in for the Coordinator that keeps them. It checks that:
//     - a conversation is made with its first question, and only what is new is
//       sent after that;
//     - another window (another computer) shows it and goes on with it;
//     - another answer, or a question in other words, leaves the ones before it
//       to be looked at;
//     - one can be found, renamed, downloaded and deleted, and nothing is
//       deleted before the person has said so;
//     - what the organisation decided about keeping them is said before one is
//       deleted, and all the time under the list;
//     - what only this browser has is moved when the person wants it;
//     - names and texts are shown as text, on a phone too.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:web-conversations   (needs a display)
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const WORKSPACE = 'wsp_1';
const stored = new Map(); // ID -> { conversation_id, title, workspace_id, messages, shown }
const questions = []; // what /ui/chat was asked
const uploads = [];
let kept = true; // whether the answer can be stored
let made = 0;
let rule = { keep_days: 0, delete_days: null, people_delete: 'yes', unrecorded: false }; // of the organisation (#622)

const idOf = (n) => `cnv_${String(n).padStart(26, '0')}`;
const publicOf = ({ messages: _, shown: __, ...c }) => c;
function path(c) {
    const out = [];
    for (let n = c.shown; n; n = c.messages[n - 1].parent) out.unshift(c.messages[n - 1]);
    return out.map((m) => ({ ...m, versions: c.messages.filter((o) => o.parent === m.parent).map((o) => o.number) }));
}
function add(c, message) {
    c.messages.push({ number: c.messages.length + 1, state: 'complete', ...message });
    c.shown = c.messages.length;
    return c.shown;
}
function make(title = 'New conversation') {
    const c = { conversation_id: idOf(++made), title, workspace_id: WORKSPACE, messages: [], shown: 0 };
    stored.set(c.conversation_id, c);
    return c;
}

function answer({ method, url, pathname, body, json, stream, res }) {
    if (pathname === '/ui/health') return json({ status: 'ok' });
    if (pathname === '/ui/models') return json({ default_model: 'own', data: [{ id: 'own' }] });
    if (pathname === '/ui/experts/identity/me') return json({ workspaces: { [WORKSPACE]: 'member' }, workspace_names: { [WORKSPACE]: 'Default' }, default_workspace_id: WORKSPACE });
    if (pathname === '/ui/attachments/extract') return json({ text: 'The code word is heron.' });
    if (pathname === '/ui/chat') {
        const asked = JSON.parse(body);
        questions.push(asked);
        if (!asked.conversation) {
            const out = stream();
            out.write(`data: ${JSON.stringify({ model: 'own', choices: [{ delta: { content: `Unkept ${asked.messages.length}` } }] })}\n\n`);
            return out.end('data: [DONE]\n\n');
        }
        const c = stored.get(asked.conversation.id);
        let { parent } = asked.conversation;
        if (asked.messages.length) {
            const { content } = asked.messages[0];
            const text = typeof content === 'string' ? content : content[0].text;
            if (!c.messages.length) c.title = text;
            parent = add(c, { role: 'user', parent, content: text, whole: content, files: asked.conversation.files });
        }
        const number = add(c, { role: 'assistant', parent, content: `Answer ${c.messages.length + 1} ${EVIL}`, model: 'own' });
        const about = { id: c.conversation_id, question: parent, answer: number };
        const out = stream();
        const say = (piece) => out.write(`data: ${JSON.stringify(piece)}\n\n`);
        say({ choices: [], nettrades: { conversation: about } });
        say({ model: 'own', choices: [{ delta: { content: c.messages[number - 1].content } }] });
        say({ choices: [], nettrades: { conversation: { ...about, kept } } });
        return out.end('data: [DONE]\n\n');
    }
    if (pathname === '/ui/conversations/memories') return json({ allowed: false, wanted: false, on: false, memories: [] });
    const [, of, more] = /^\/ui\/conversations\/conversations(?:\/([^/]+))?(\/.*)?$/.exec(pathname) || [];
    if (!pathname.startsWith('/ui/conversations/')) return false;
    const nothing = () => { res.writeHead(204); res.end(); };
    const all = [...stored.values()].filter((c) => c.messages.length).reverse();
    if (!of) {
        if (method === 'POST') return json(publicOf(make()), 201);
        if (method === 'DELETE') { stored.clear(); return json({ deleted: all.length }); }
        const from = Number(new URL(url, 'http://x').searchParams.get('before') || 0);
        return json({ conversations: all.slice(from, from + 50).map(publicOf), next: all.length > from + 50 ? String(from + 50) : null });
    }
    if (of === 'rules') return json({ workspaces: [{ workspace_id: WORKSPACE, models: rule, agents: rule }] });
    if (of === 'search') return json({ found: all.filter((c) => c.title.includes('rent')).map((c) => ({ ...publicOf(c), number: 1, excerpt: `the rent ${EVIL}` })) });
    if (of === 'upload') {
        const given = JSON.parse(body);
        uploads.push(given);
        const c = make(given.title);
        given.messages.forEach((m, i) => add(c, { ...m, parent: i }));
        return json(publicOf(c), 201);
    }
    const c = stored.get(of);
    if (!c) return json({ detail: 'no such conversation' }, 404);
    if (more?.startsWith('/messages/')) return json({ ...c.messages[Number(more.split('/')[2]) - 1], content: c.messages[Number(more.split('/')[2]) - 1].whole });
    if (method === 'DELETE') { stored.delete(of); return nothing(); }
    if (method === 'PATCH') {
        const { title, show } = JSON.parse(body);
        if (title) c.title = title;
        if (show) for (c.shown = show; c.messages.some((m) => m.parent === c.shown);) c.shown = c.messages.findLast((m) => m.parent === c.shown).number;
        return nothing();
    }
    const messages = path(c);
    const before = Number(new URL(url, 'http://x').searchParams.get('before'));
    const until = before ? messages.findIndex((m) => m.number === before) : messages.length;
    const from = Math.max(0, until - 100);
    return json({ ...publicOf(c), messages: messages.slice(from, until).map(({ whole: _, ...m }) => m), earlier: from > 0 });
}

app.whenReady().then(async () => {
    const { base, asked } = await webApp({ '/': ['index.html', { version: '9.9', user_name: 'Ada' }] }, answer);
    const checks = {};
    const p = await visit(`${base}/`);
    const box = "document.getElementById('message-input')";
    const send = "document.getElementById('send-btn')";
    const type = (words) => p.js(`${box}.value = ${JSON.stringify(words)}; ${box}.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true })); 0;`);
    const said = () => p.js("[...document.querySelectorAll('.message .content')].map((m) => m.textContent.replace(/ <img.*/s, '')).join('|')");
    const shows = (text) => p.until(`"${text}"`, `[...document.querySelectorAll('.message .content')].map((m) => m.textContent.replace(/ <img.*/s, '')).join('|') === ${JSON.stringify(text)} && ${send}.title === 'Send'`);
    const press = (what) => p.js(`${what}.click(); 0;`);
    const message = (n, title) => `document.querySelectorAll('.message')[${n}].querySelector('[title="${title}"]')`;
    const titles = () => p.js("[...document.querySelectorAll('.conv-open span')].map((c) => c.textContent).join('|')");
    const menu = async (n, label) => {
        await press(`document.querySelectorAll('.conv-more')[${n}]`);
        await press(`[...document.querySelectorAll('.conv-menu button')].find((b) => b.textContent === '${label}')`);
    };
    const dialog = "document.querySelector('.chat-dialog')";
    const reload = async (query = '') => { await p.win.loadURL(`${base}/${query}`); await p.until('the models', "document.getElementById('model-select').options.length > 0"); };

    // The first question makes the conversation, and the next one only adds to it.
    await p.until('the models', "document.getElementById('model-select').options.length > 0");
    await p.until('an empty chat', "document.querySelectorAll('.conv-item').length === 1");
    checks.nothingIsMadeBeforeAQuestion = stored.size === 0;
    await type('When is the rent due?');
    await shows('When is the rent due?|Answer 2');
    await type('And in Spain?');
    await shows('When is the rent due?|Answer 2|And in Spain?|Answer 4');
    checks.onlyWhatIsNewIsSent = JSON.stringify(questions) === JSON.stringify([
        { messages: [{ role: 'user', content: 'When is the rent due?' }], conversation: { parent: 0, id: idOf(1) } },
        { messages: [{ role: 'user', content: 'And in Spain?' }], conversation: { parent: 2, id: idOf(1) } },
    ]);
    checks.thisBrowserKeepsNothing = await p.js("localStorage.getItem('nettrades-conv') === null");

    // On another computer.
    await reload();
    await shows('When is the rent due?|Answer 2|And in Spain?|Answer 4');
    await press(message(3, 'Regenerate'));
    await shows('When is the rent due?|Answer 2|And in Spain?|Answer 5');
    checks.askedAgainWithoutAMessage = JSON.stringify(questions.at(-1)) === JSON.stringify({ messages: [], conversation: { parent: 3, id: idOf(1) } });
    checks.whichVersion = await p.js("document.querySelector('.versions').textContent") === '‹2/2›';
    await press(message(3, 'The one before'));
    await shows('When is the rent due?|Answer 2|And in Spain?|Answer 4');
    await press(message(0, 'Edit'));
    await p.until('the question to change', `${box}.value === 'When is the rent due?'`);
    await type('When is the rent due in Rome?');
    await shows('When is the rent due in Rome?|Answer 7');
    checks.aChangedQuestionStandsBeside = questions.at(-1).conversation.parent === 0 && await p.js("document.querySelectorAll('.versions').length") === 1;
    await press(message(0, 'The one before'));
    await shows('When is the rent due?|Answer 2|And in Spain?|Answer 5');

    // Files: the Coordinator has them, and gives them back to change a question.
    await press("document.getElementById('new-chat')");
    await p.js(`(() => {
        const input = document.getElementById('file-input');
        const all = new DataTransfer();
        all.items.add(new File(['abc'], 'plan.pdf', { type: 'application/pdf' }));
        input.files = all.files;
        input.dispatchEvent(new Event('change'));
    })(); 0;`);
    await p.until('the file', "document.querySelectorAll('.attachment-chip').length === 1");
    kept = false;
    await type('What is it?');
    await shows('What is it?|Answer 2');
    checks.filesAreNamed = JSON.stringify(questions.at(-1).conversation.files) === '["plan.pdf"]';
    checks.anAnswerThatIsNotStoredSaysSo = await p.js("document.querySelector('.note').textContent.startsWith(\"The Coordinator couldn't store this answer.\")");
    kept = true;
    await reload();
    await shows('What is it?|Answer 2');
    await press(message(0, 'Edit'));
    await p.until('the file again', "document.querySelectorAll('.attachment-chip').length === 1");
    await type('What is it about?');
    await shows('What is it about?|Answer 4');
    checks.filesComeBack = JSON.stringify(questions.at(-1).messages[0].content[1]) === JSON.stringify({ type: 'text', text: 'File: plan.pdf\nThe code word is heron.' });

    // Finding, naming, downloading, deleting.
    const search = "document.getElementById('conversation-search')";
    await p.js(`${search}.value = 'rent'; ${search}.dispatchEvent(new Event('input')); 0;`);
    await p.until('what was found', "document.querySelectorAll('.conv-open small').length === 1");
    checks.foundIsText = await p.js("document.querySelector('.conv-open small').textContent.startsWith('the rent <img') && document.title !== 'owned' && !document.querySelector('aside img')");
    await press("document.querySelector('.conv-open')");
    await shows('When is the rent due?|Answer 2|And in Spain?|Answer 5');
    await p.js(`${search}.value = ''; ${search}.dispatchEvent(new Event('input')); 0;`);
    await p.until('the whole list', "document.querySelectorAll('.conv-more').length === 2");
    await menu(1, 'Rename');
    await p.js(`${dialog}.querySelector('input').value = ${JSON.stringify(`Rent ${EVIL}`)}; 0;`);
    await press(`${dialog}.querySelector('[type=submit]')`);
    await p.until('the new name', "document.getElementById('chat-title').textContent.startsWith('Rent <img')");
    checks.aNameIsText = stored.get(idOf(1)).title === `Rent ${EVIL}` && await p.js("document.title !== 'owned' && !document.querySelector('aside img')");
    const saved = new Promise((r) => { p.win.webContents.session.once('will-download', (event, item) => { r(`${item.getURL().slice(base.length)} ${item.getFilename()}`); event.preventDefault(); }); });
    await menu(1, 'Download');
    checks.download = await saved === `/ui/conversations/conversations/${idOf(1)}/download conversation.jsonl`;
    await menu(1, 'Delete');
    checks.deletingAsksFirst = await p.js(`${dialog}.textContent.includes("can't be brought back") && document.activeElement.textContent === 'Cancel'`) && stored.size === 2;
    await press("document.activeElement");
    await p.until('the question to close', `!${dialog}`);
    checks.cancelDeletesNothing = stored.size === 2;
    await menu(1, 'Delete');
    await press(`${dialog}.querySelector('.danger')`);
    await shows('What is it about?|Answer 4');
    checks.deleted = !stored.has(idOf(1)) && await titles() === 'What is it?';

    // The organisation decides how long they are kept, and who may delete them.
    const keptFor = "document.getElementById('kept-for')";
    checks.saysHowLong = await p.js(`!${keptFor}.hidden && ${keptFor}.textContent.startsWith('Kept until it is deleted') && ${keptFor}.textContent.includes('You can delete it.')`);
    rule = { keep_days: 365, delete_days: 400, people_delete: 'list' };
    await reload();
    await p.until('the rule', `${keptFor}.textContent.startsWith('Deleted 400 days after the last message')`);
    await menu(0, 'Delete');
    checks.saysWhatIsKept = await p.js(`${dialog}.textContent.includes("You won't see it any more. Your organisation keeps it until 400 days after its last message.")`);
    await press(`${dialog}.querySelector('.plain')`);
    rule = { keep_days: 0, delete_days: null, people_delete: 'no' };
    await reload();
    await p.until('the other rule', `${keptFor}.textContent.includes("doesn't let you delete it")`);
    await press("document.querySelector('.conv-more')");
    checks.nothingToDeleteWith = await p.js("[...document.querySelectorAll('.conv-menu button')].map((b) => b.textContent).join()") === 'Rename,Download';
    rule = { keep_days: 0, delete_days: null, people_delete: 'yes', unrecorded: true };

    // A chat without a record, where the organisation allows it.
    const without = "document.getElementById('new-unrecorded')";
    checks.notOfferedUnlessAllowed = await p.js(`${without}.hidden && getComputedStyle(${without}).display === 'none'`);
    await reload();
    await p.until('the offer to chat without a record', `!${without}.hidden`);
    await press(without);
    checks.saysThatNothingIsKept = await p.js(`document.getElementById('input-hint').textContent.startsWith('Nobody keeps this chat.') && getComputedStyle(document.getElementById('chat-title'), '::before').content.includes('🕶') && ${keptFor}.textContent.startsWith('🕶 Not kept') && ${keptFor}.textContent.includes('still sees that you asked')`);
    const [there, sentBefore] = [stored.size, asked.length];
    await type('A delicate question');
    await shows('A delicate question|Unkept 1');
    await type('And another');
    await shows('A delicate question|Unkept 1|And another|Unkept 3');
    checks.theCoordinatorStoresNothing = stored.size === there && !asked.slice(sentBefore).some((a) => a.includes('/ui/conversations/'))
        && questions.slice(-2).every((q) => !('conversation' in q)) && questions.at(-1).messages.length === 3;
    checks.neitherDoesTheBrowser = await p.js("!JSON.stringify({ ...localStorage, ...sessionStorage }).includes('delicate')");
    checks.markedInTheList = (await titles()).startsWith('🕶 A delicate question');
    if (process.env.SHOTS) {
        await p.js("document.getAnimations().forEach((a) => a.finish()); new Promise((r) => setTimeout(r, 300))");
        await p.win.webContents.capturePage();
        require('node:fs').writeFileSync(`${process.env.SHOTS}/unrecorded.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await reload();
    await shows('What is it about?|Answer 4');
    checks.goneAfterwards = await titles() === 'What is it?' && !await p.js("document.body.classList.contains('unrecorded')");
    rule = { keep_days: 0, delete_days: null, people_delete: 'yes', unrecorded: false };

    // What only this browser has, with something that would do harm.
    const old = [
        { id: 'c2', title: 'Newer', createdAt: 1766000000000, messages: [{ role: 'user', content: 'Two' }, { role: 'assistant', content: 'Yes', model: 'own' }] },
        { id: 'c1', title: `Older ${EVIL}`, createdAt: 1765000000000, messages: [{ role: 'user', content: 'One' }, { role: 'assistant', content: '', note: 'No answer' }] },
        { id: 'c0', title: 'New chat', createdAt: 1764000000000, messages: [] },
    ];
    await p.js(`localStorage.setItem('nettrades-conv', ${JSON.stringify(JSON.stringify(old))}); 0;`);
    await reload();
    await p.until('the offer', "!document.getElementById('move-offer').hidden");
    checks.nothingMovesByItself = uploads.length === 0 && await p.js("document.getElementById('move-offer').textContent.startsWith('2 earlier conversations are only in this browser.')");
    await press("document.querySelector('#move-offer button')");
    await p.until('the end of the move', "document.getElementById('move-offer').hidden && document.querySelectorAll('.conv-item').length === 3");
    checks.moved = uploads.map((u) => `${u.title.slice(0, 5)} ${u.created_at} ${u.messages.length}`).join('|') === 'Older 2025-12-06T05:46:40.000Z 1|Newer 2025-12-17T19:33:20.000Z 2'
        && await p.js("localStorage.getItem('nettrades-conv') === null");

    // A long conversation and a long list come in parts.
    const long = make('Long');
    for (let n = 1; n <= 130; n++) add(long, { role: n % 2 ? 'user' : 'assistant', parent: n - 1, content: `m${n}` });
    for (let n = 0; n < 60; n++) add(make(`Other ${n}`), { role: 'user', parent: 0, content: 'x' });
    await reload();
    await p.until('the list', "document.querySelectorAll('.conv-item').length === 50");
    await press("document.querySelector('.conv-next')");
    await p.until('the rest of the list', "document.querySelectorAll('.conv-item').length === 64 && !document.querySelector('.conv-next')");
    await press("[...document.querySelectorAll('.conv-open')].find((c) => c.title === 'Long')");
    await p.until('the last messages', "document.querySelectorAll('.message').length === 100");
    await press("document.querySelector('.earlier')");
    await p.until('all messages', "document.querySelectorAll('.message').length === 130 && !document.querySelector('.earlier')");
    checks.inTheirOrder = (await said()).startsWith('m1|m2|m3|') && (await said()).endsWith('|m129|m130');

    // On a phone.
    p.win.setContentSize(390, 780);
    await press("document.getElementById('mobile-menu')");
    await p.until('the sidebar', "document.querySelector('.sidebar').getBoundingClientRect().left === 0");
    checks.fitsAPhone = await p.js("document.documentElement.scrollWidth <= innerWidth && document.querySelector('.conv-more').getBoundingClientRect().right <= document.querySelector('.sidebar').getBoundingClientRect().right");
    await press("document.getElementById('sidebar-close')");
    p.win.setContentSize(1200, 800);

    await press("document.getElementById('delete-all')");
    checks.allAsksFirst = stored.size > 60;
    await press(`${dialog}.querySelector('.danger')`);
    await p.until('an empty list', "document.querySelectorAll('.conv-item').length === 1 && !document.querySelector('.message')");
    checks.allDeleted = stored.size === 0 && asked.includes('DELETE /ui/conversations/conversations?all=true');

    checks.pageFollowsThePolicy = p.violations.length === 0;
    finish(checks, { violations: p.violations });
});
