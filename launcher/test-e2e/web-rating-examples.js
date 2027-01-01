// =============================================================================
// FILE: launcher/test-e2e/web-rating-examples.js
// PURPOSE:
//   Rated answers that administrators may read (#609), in a real browser
//   window, with a stand-in for the Coordinator. It checks that:
//     - the tick comes with a rating, and is off;
//     - with it, the rating says where the answer is, and never the texts;
//     - taking away the tick or the rating takes the permission away;
//     - what couldn't be saved isn't shown as saved;
//     - nobody is offered it when the organisation doesn't want it;
//     - an administrator gets one file out of several pages, or none when one
//       of them fails.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:web-rating-examples   (needs a display)
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('fs');
const path = require('path');
const { app, visit, finish, wait } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const CONVERSATION = `cnv_${'1'.repeat(26)}`;
const REQUEST = `req_${'a'.repeat(32)}`;
const about = { conversation_id: CONVERSATION, title: 'Rent', workspace_id: 'wsp_1', agents: false };
const messages = [
    { number: 1, parent: 0, role: 'user', state: 'complete', content: 'When is the rent due?', versions: [1] },
    { number: 2, parent: 1, role: 'assistant', state: 'complete', content: 'On Monday.', model: 'own', request: REQUEST, versions: [2] },
];
const sent = []; // the ratings
const marks = [];
const read = []; // the pages that the administrator's browser asked for
let offered = true;
let refuse = false;
let broken = false;

function pages(url, json) {
    const query = new URL(url, 'http://x').searchParams;
    read.push(query.get('before') || 'first');
    const example = (n) => ({ id: String(n), prompt: `Question ${n} ${EVIL}`, answer: 'Yes.\nReally.' });
    if (!query.get('before')) return json({ examples: [example(1), example(2)], left_out: 1, next: 'p 2' });
    return broken ? json({ detail: 'the Coordinator is being updated' }, 503) : json({ examples: [example(3)], left_out: 0, next: null });
}

function answer({ method, url, pathname, body, json, res }) {
    if (pathname === '/ui/health') return json({ status: 'ok' });
    if (pathname === '/ui/models') return json({ default_model: 'own', data: [{ id: 'own' }] });
    if (pathname === '/ui/experts/identity/me') return json({ workspaces: { wsp_1: 'member' }, workspace_names: { wsp_1: 'Default' }, default_workspace_id: 'wsp_1' });
    if (pathname === '/ui/experts/ratings/session') return json({ wanted: true, ask_days: 0, examples: offered });
    if (pathname.startsWith('/ui/experts/ratings/answers/')) {
        if (refuse) return json({ detail: 'no such answer' }, 404);
        sent.push([pathname.split('/').at(-1), JSON.parse(body)]);
        res.writeHead(204);
        return res.end();
    }
    if (pathname === '/admin/api/coordinator/ratings/examples') return pages(url, json);
    if (pathname === '/ui/conversations/conversations') return json({ conversations: [about], next: null });
    if (pathname === '/ui/conversations/conversations/rules') return json({ workspaces: [] });
    if (pathname === `/ui/conversations/conversations/${CONVERSATION}`) return json({ ...about, messages, earlier: false });
    if (method === 'PUT' && pathname.endsWith('/messages/2/marks')) {
        marks.push(JSON.parse(body));
        for (const [k, v] of Object.entries(marks.at(-1))) if (v === null) delete messages[1][k]; else messages[1][k] = v;
        res.writeHead(204);
        return res.end();
    }
    return false;
}

app.whenReady().then(async () => {
    const site = await webApp({ '/chat': ['index.html', { user_name: 'Mia' }], '/admin': ['admin.html', { user_name: 'Ada', is_admin: 'yes' }] }, answer);
    const checks = {};
    const violations = [];
    const shot = async (p, name) => {
        if (!process.env.SHOTS) return;
        await wait(600);
        await p.win.webContents.capturePage(); // the first one can be older than the page
        fs.writeFileSync(path.join(process.env.SHOTS, `${name}.png`), (await p.win.webContents.capturePage()).toPNG());
    };
    const arrives = async (n) => {
        for (const end = Date.now() + 10_000; marks.length < n;) {
            if (Date.now() > end) throw new Error(`only ${marks.length} of ${n} marks came`);
            await wait(25);
        }
    };
    const chat = async () => {
        const p = await visit(`${site.base}/chat`);
        await p.until('the answer', "document.querySelector('.message.assistant .rating')");
        return p;
    };
    const line = "document.querySelector('.rating-example')";
    const shown = `${line} && !${line}.hidden`;
    const box = `${line}.querySelector('input')`;
    const thumb = (p, title) => p.js(`document.querySelector(${JSON.stringify(`.message.assistant [title="${title}"]`)}).click(); 0;`);
    const where = { conversation_id: CONVERSATION, number: 2 };

    // ── In the chat ──
    const p = await chat();
    checks.notBeforeARating = await p.js(`!${line}`);
    await thumb(p, "It didn't help");
    await p.until('the tick', shown);
    checks.itIsOff = await p.js(`!${box}.checked`);
    checks.itSaysWhoReads = await p.js(`${line}.textContent.includes('Administrators may read this question and answer') && ${line}.textContent.includes('don’t see your name')`);
    await arrives(1);
    await p.js(`${box}.click(); 0;`);
    await arrives(2);
    await shot(p, 'rating-example');
    await p.until('the box again', `!${box}.disabled`);
    await p.js("[...document.querySelectorAll('.rating-reasons button')].find((b) => b.textContent === 'Out of date').click(); 0;");
    await arrives(3);
    checks.theReasonKeepsTheTick = await p.js(`${box}.checked`);
    await p.win.loadURL(`${site.base}/chat`);
    await p.until('the tick again', `${shown} && ${box}.checked`);
    refuse = true;
    await p.js(`${box}.click(); 0;`);
    await p.until('that it is not saved', `${line}.textContent.includes('Not saved: no such answer.')`);
    checks.whatFailedIsNotShown = await p.js(`${box}.checked`);
    refuse = false;
    await p.js(`${box}.click(); 0;`);
    await arrives(4);
    await p.until('the box again', `!${box}.disabled`);
    await p.js(`${box}.click(); 0;`);
    await arrives(5);
    await p.until('the box again', `!${box}.disabled`);
    await thumb(p, "It didn't help"); // takes the rating back
    await arrives(6);
    checks.goneWithTheRating = await p.js(`!${line}`);
    await thumb(p, 'It helped');
    await arrives(7);
    await p.until('the tick', shown);
    checks.offAgain = await p.js(`!${box}.checked`);
    checks.whereAndNeverWhat = JSON.stringify(sent) === JSON.stringify([
        { helpful: false }, { helpful: false, example: where }, { helpful: false, reason: 'outdated', example: where },
        { helpful: false, reason: 'outdated' }, { helpful: false, reason: 'outdated', example: where }, { helpful: null }, { helpful: true },
    ].map((b) => [REQUEST, b]));
    checks.theConversationKnowsIt = JSON.stringify(marks.map((m) => m.example)) === JSON.stringify([null, true, true, null, true, null, null]);

    // The organisation doesn't want it.
    offered = false;
    const q = await chat();
    await q.until('the question whether', line);
    await wait(300);
    checks.notOffered = await q.js(`${line}.hidden && getComputedStyle(${line}).display === 'none'`);

    // ── In the admin console ──
    const a = await visit(`${site.base}/admin?tab=models`);
    const panel = "document.querySelector('.rating-examples')";
    await a.until('the button', `${panel}?.querySelector('button')`);
    await a.js(`window.files = []; const make = URL.createObjectURL; URL.createObjectURL = (b) => { b.text().then((t) => window.files.push(t)); return make.call(URL, b); };
        document.addEventListener('click', (e) => { if (e.target.download) e.preventDefault(); }, true);
        HTMLAnchorElement.prototype.click = function () { window.named = this.download; }; 0;`);
    broken = true;
    await a.js(`${panel}.querySelector('button').click(); 0;`);
    await a.until('why not', `${panel}.textContent.includes('Not downloaded: the Coordinator is being updated')`);
    checks.noHalfFile = await a.js('window.files.length === 0 && !window.named');
    broken = false;
    await a.js(`${panel}.querySelector('button').click(); 0;`);
    await a.until('the file', 'window.files.length === 1');
    checks.howMany = await a.js(`${panel}.textContent.includes("3 in the file. 1 can't be read any more.")`);
    const lines = (await a.js('window.files[0]')).trimEnd().split('\n').map((l) => JSON.parse(l));
    checks.aLineForEach = lines.length === 3 && lines[2].prompt === `Question 3 ${EVIL}` && await a.js("window.named === 'rated-answers.jsonl'");
    checks.pageAfterPage = JSON.stringify(read) === JSON.stringify(['first', 'p 2', 'first', 'p 2']);
    await shot(a, 'rating-examples');
    for (const page of [p, q, a]) violations.push(...page.violations);
    checks.pagesFollowThePolicy = violations.length === 0;
    finish(checks, { violations, sent, marks, read });
});
