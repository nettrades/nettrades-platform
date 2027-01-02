// =============================================================================
// FILE: launcher/test-e2e/web-search.js
// PURPOSE:
//   A chat that searches the web (#283) in a real browser window
//   (static/web-chat.js, chat.js, sources.js). It checks that:
//     - there is no button until an administrator allows it, nor for the agents;
//     - an empty chat becomes one and back, a chat with messages stays what it
//       is, and a new one begins beside it;
//     - documents, files, projects and memory aren't in it, and nothing of them
//       is sent, even when the person had them turned on;
//     - the words that were sent and the addresses are shown as text, a page
//       opens only by a click, and an address that isn't one of the web is no
//       link;
//     - it is there again after the page was loaded again.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:web-search   (needs a display). With SHOTS=<folder> it
//   also saves pictures.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const [WS, OTHER] = ['7', '8'].map((n) => `wsp_${n.repeat(26)}`);
const cnv = (n) => `cnv_${String(n).padStart(26, '0')}`;
const ME = `prn_${'1'.repeat(26)}`;
const SOURCES = [
    { number: 1, name: `The wall ${EVIL}`, address: 'https://harbour.example/wall', text: `412 m long ${EVIL}`, read_at: '2027-01-02T10:00:00+00:00' },
    { number: 2, name: 'A program', address: 'javascript:alert(1)', text: 'x', read_at: '2027-01-02T10:00:00+00:00' },
];
const conversations = [];
const made = []; // what the page asked for when it made a chat
const questions = [];

function answer({ method, pathname, body, json, stream, res, req }) {
    if (pathname === '/ui/experts/identity/me') return json({ principal_id: ME, workspaces: { [WS]: 'member', [OTHER]: 'member' }, workspace_names: { [WS]: 'Research', [OTHER]: 'Sales' }, default_workspace_id: WS });
    if (pathname === '/ui/health') return json({ status: 'ok' });
    if (pathname === '/ui/models') return json({ default_model: 'acme', data: [{ id: 'acme' }] });
    if (pathname === '/ui/conversations/conversations/web') return json({ allowed: req.headers['x-nettrades-workspace'] === WS });
    if (pathname === '/ui/conversations/conversations/rules') return json({ workspaces: [], reads_others: false });
    if (pathname === '/ui/conversations/conversations') {
        if (method === 'GET') return json({ conversations, next: null });
        made.push(JSON.parse(body));
        conversations.unshift({ conversation_id: cnv(conversations.length + 1), title: 'How long?', workspace_id: WS, project_id: null, web: false, agents: false, ...made.at(-1) });
        return json(conversations[0], 201);
    }
    const one = conversations.find((c) => pathname === `/ui/conversations/conversations/${c.conversation_id}`);
    if (one) {
        const about = one.web && { searched: `How long? ${EVIL}`, sources: SOURCES.map(({ text: _, ...s }) => s) };
        return json({ ...one, earlier: false, messages: [{ number: 1, role: 'user', content: 'How long?', state: 'complete' }, { number: 2, parent: 1, role: 'assistant', content: '412 m [1].', state: 'complete', ...about }] });
    }
    if (pathname === '/ui/chat') {
        const asked = JSON.parse(body);
        questions.push(asked);
        const about = { conversation: { id: asked.conversation.id, question: 1, answer: 2, kept: true }, ...(asked.web && { searched: `How long? ${EVIL}`, sources: SOURCES }) };
        stream().write(`data: ${JSON.stringify({ choices: [], nettrades: about })}\n\n`);
        res.write(`data: ${JSON.stringify({ model: 'acme', choices: [{ delta: { content: '412 m [1].' }, finish_reason: 'stop' }] })}\n\n`);
        return res.end('data: [DONE]\n\n');
    }
    return false;
}

app.whenReady().then(async () => {
    const site = await webApp({ '/chat': ['index.html', { user_name: 'mia' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/chat`);
    const web = "document.getElementById('web-btn')";
    const there = (id) => `document.getElementById('${id}').offsetHeight > 0`;
    const pressed = `${web}.getAttribute('aria-pressed') === 'true'`;
    const last = "[...document.querySelectorAll('.message.assistant')].at(-1)";
    const press = (id) => p.js(`document.getElementById('${id}').click(); 0;`);
    const choose = (id, value) => p.js(`(() => { const s = document.getElementById('${id}'); s.value = '${value}'; s.dispatchEvent(new Event('change')); })(); 0;`);
    const ask = async (words) => {
        const before = questions.length;
        await p.js(`(() => { const box = document.getElementById('message-input'); box.value = '${words}'; box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true })); })(); 0;`);
        await p.until('the answer', `${last} && ${last}.textContent.includes('412 m') && document.getElementById('send-btn').title === 'Send'`);
        if (questions.length !== before + 1) throw new Error('it was not asked once');
        return questions.at(-1);
    };
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 400))');
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };

    await p.until('the button', there('web-btn'));
    checks.offAtFirst = await p.js(`!(${pressed}) && !(${there('web-here')}) && ${there('attach-btn')}`);
    await press('documents-btn'); // the person likes answers from documents
    await choose('model-select', 'agents');
    checks.notOfTheAgents = await p.js(`!(${there('web-btn')})`);
    await choose('model-select', '');
    await choose('workspace-select', OTHER);
    await p.until('that it is not allowed there', `!(${there('web-btn')})`);
    await choose('workspace-select', WS);
    await p.until('the button again', there('web-btn'));
    checks.onlyWhereItIsAllowed = true;

    // An empty chat becomes one, and back.
    await press('web-btn');
    checks.saysWhatItIs = await p.js(`${pressed} && ${there('web-here')} && document.getElementById('web-here').textContent.includes('leaves the organisation')`);
    checks.nothingOfTheInside = await p.js(`!(${there('documents-btn')}) && !(${there('attach-btn')})`);
    await press('web-btn');
    checks.andBack = await p.js(`!(${pressed}) && ${there('documents-btn')} && ${there('attach-btn')} && !(${there('web-here')})`);
    await press('web-btn');
    await picture('web-chat-empty.png');

    const asked = await ask('How long?');
    checks.onlyTheQuestionIsSent = made.length === 1 && JSON.stringify(made[0]) === '{"web":true}'
        && asked.web === true && !('documents' in asked) && !('memory' in asked) && !('assistant' in asked);
    const title = await p.js(`${last}.querySelector('.sources h4').textContent`);
    checks.saysWhatWasSent = title === `Searched the web for “How long? ${EVIL}”. Check what matters.`;
    checks.textStaysText = await p.js("document.title !== 'owned' && !document.querySelector('.message img, .message script')");
    await p.js(`${last}.querySelector('.source-number').click(); 0;`);
    checks.theNumberOpensItsSource = await p.js(`${last}.querySelector('.sources details').open`);
    const links = await p.js(`[...${last}.querySelectorAll('.sources a')].map((a) => [a.getAttribute('href'), a.textContent, a.target, a.rel])`);
    checks.onlyAddressesOfTheWebAreLinks = JSON.stringify(links) === JSON.stringify([['https://harbour.example/wall', 'https://harbour.example/wall', '_blank', 'noopener noreferrer nofollow']]);
    checks.markedInTheList = await p.js("document.querySelector('.conv-item.active').textContent.startsWith('🌐 ')");
    await picture('web-chat.png');

    // It stays one, and another one begins beside it.
    await press('web-btn');
    checks.aNewOneBeside = await p.js(`${pressed} && !document.querySelector('.message') && document.querySelectorAll('.conv-item').length === 2`);
    await press('web-btn');
    const inside = await ask('How long is it?');
    checks.anotherChatIsNone = JSON.stringify(made[1]) === '{}' && !('web' in inside) && inside.documents === true;

    await p.win.loadURL(`${site.base}/chat`);
    await p.until('the list', "document.querySelectorAll('.conv-item').length === 2");
    await p.js("[...document.querySelectorAll('.conv-item')].find((c) => c.textContent.startsWith('🌐')).click(); 0;");
    await p.until('the chat again', `${last} && ${last}.querySelector('.sources a')`);
    checks.thereAgain = await p.js(`${pressed} && ${there('web-here')} && !(${there('documents-btn')}) && !document.querySelector('.sources blockquote')`);
    p.win.setContentSize(390, 780);
    await p.until('the narrow page', 'innerWidth < 500');
    checks.fitsAPhone = await p.js('document.documentElement.scrollWidth <= innerWidth');
    await picture('web-chat-narrow.png');
    checks.pagesFollowThePolicy = p.violations.length === 0;
    finish(checks, { violations: p.violations, links, title });
});
