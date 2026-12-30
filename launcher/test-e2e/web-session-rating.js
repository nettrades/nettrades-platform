// =============================================================================
// FILE: launcher/test-e2e/web-session-rating.js
// PURPOSE:
//   "How is this session going?" (#609, session-rating.js) in a real window of
//   the chat, and the numbers on the administrator's page. It checks that the
//   page asks only after a few answers, only when the Coordinator says so and
//   once; what is sent; that a person can say "not now" and "don't ask me";
//   and that the question stays with its conversation.
//
//   Run: npm run test:web-session-rating   (needs a display).
//   test/screens.test.js runs it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish, wait } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const sent = []; // [method, path, body] about sessions
let due = true; // what the Coordinator says
let wanted = true;
let askDays = 14;
let answers = 0;
const id = (n) => `req_${String(n).padStart(32, '0')}`;

const SESSIONS = [
    { model: `acme ${EVIL}`, version: '1.5.0', first_at: '2026-12-20T10:00:00Z', said: { bad: 1, fine: 1, good: 8 } },
    { model: `acme ${EVIL}`, version: '1.4.0', first_at: '2026-11-20T10:00:00Z', said: null },
    { model: `acme ${EVIL}`, version: '1.3.0', first_at: '2026-10-20T10:00:00Z', said: { bad: 5, fine: 0, good: 5 } },
    { model: 'other', version: '', first_at: '2026-12-20T10:00:00Z', said: { bad: 0, fine: 0, good: 5 } },
];

function answer({ method, pathname, body, json, stream, res }) {
    if (pathname === '/ui/experts/identity/me') return json({ workspaces: {}, workspace_names: {}, default_workspace_id: 'x' });
    if (pathname.startsWith('/ui/experts/ratings/')) {
        const data = body ? JSON.parse(body) : undefined;
        sent.push([method, pathname.slice('/ui/experts/ratings/'.length), data]);
        if (pathname.endsWith('/ask')) return json({ ask: due });
        if (method === 'PUT') wanted = data.wanted;
        return json({ wanted, ask_days: askDays });
    }
    if (pathname === '/admin/api/coordinator/ratings/sessions') return json({ sessions: SESSIONS });
    if (pathname === '/ui/health') return json({ status: 'ok' });
    if (pathname === '/ui/models') return json({ default_model: 'acme', data: [{ id: 'acme' }] });
    if (pathname === '/ui/chat') {
        res.setHeader('X-Request-Id', id(answers += 1));
        stream().write(`data: ${JSON.stringify({ model: 'acme', choices: [{ delta: { content: 'Yes.' } }] })}\n\n`);
        return res.end('data: [DONE]\n\n');
    }
    return false;
}

app.whenReady().then(async () => {
    const site = await webApp({ '/chat': ['index.html', { user_name: 'Mia' }], '/nobody': ['index.html', {}], '/admin': ['admin.html', { user_name: 'Ada', is_admin: 'yes' }] }, answer);
    const checks = {};
    const violations = [];
    const box = "document.getElementById('session-rating')";
    const open = async (where = '/chat') => {
        const p = await visit(`${site.base}${where}`);
        // A conversation of its own, once the page knows who can answer.
        if (!where.startsWith('/admin')) {
            await p.until('the models', "document.getElementById('model-select').options.length > 0 && document.getElementById('status-text').textContent === 'Online'");
            await p.js("document.getElementById('new-chat').click(); 0;");
        }
        const button = (text) => `[...${box}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(text)})`;
        const talk = async (times) => {
            for (let i = 0; i < times; i += 1) {
                const before = await p.js("document.querySelectorAll('.message.assistant .message-meta').length");
                await p.js("document.getElementById('message-input').value = 'Is it?'; document.getElementById('send-btn').click(); 0;");
                await p.until('the answer', `document.querySelectorAll('.message.assistant .message-meta').length === ${before + 1} && document.getElementById('send-btn').title === 'Send'`);
            }
        };
        return { ...p, talk, press: (text) => p.js(`${button(text)}.click(); 0;`), shown: `!${box}.hidden` };
    };
    const about = (what) => sent.filter(([, where]) => where === what);

    const p = await open();
    await p.talk(2);
    checks.notAfterTwoAnswers = about('session/ask').length === 0 && await p.js(`${box}.hidden`);
    await p.talk(1);
    await p.until('the question', p.shown);
    checks.whatItSays = await p.js(`${box}.textContent === 'How is this session going?BadFineGoodDon’t ask me✕'`);
    checks.theBoxKeepsTheFocus = await p.js("document.activeElement === document.getElementById('message-input') || document.activeElement === document.body");
    if (process.env.SHOTS) {
        await p.js('new Promise((r) => setTimeout(r, 900))');
        await p.win.webContents.capturePage(); // the first one can be older than the page
        fs.writeFileSync(path.join(process.env.SHOTS, 'session-rating.png'), (await p.win.webContents.capturePage()).toPNG());
    }
    // It belongs to its conversation, and waits there.
    await p.js("document.getElementById('new-chat').click(); 0;");
    checks.notInAnotherConversation = await p.js(`${box}.hidden`);
    await p.js("[...document.querySelectorAll('.conv-item')].at(-1).click(); 0;");
    await p.until('the question again', p.shown);
    await p.talk(1);
    await p.press('Fine');
    await p.until('the thanks', `${box}.textContent === 'Thank you.'`);
    checks.onlyTheWordAndTheIds = JSON.stringify(about('sessions')) === JSON.stringify([['POST', 'sessions', { rating: 'fine', requests: [1, 2, 3, 4].map(id) }]]);
    await p.until('that it goes away', `${box}.hidden`);
    await p.talk(3);
    checks.askedOnce = about('session/ask').length === 1 && await p.js(`${box}.hidden`);

    // Not now, and not any more.
    const q = await open();
    await q.talk(3);
    await q.until('the question', q.shown);
    await q.press('✕');
    checks.notNow = await q.js(`${box}.hidden`) && about('sessions').length === 1;
    const r = await open();
    await r.talk(3);
    await r.until('the question', r.shown);
    await r.press('Don’t ask me');
    await r.until('that it is off', `${box}.textContent.startsWith('You won’t be asked again.')`);
    checks.neverAgain = wanted === false;
    // The menu has the switch.
    const tick = "document.getElementById('session-ask')";
    await r.js("document.getElementById('settings-toggle').click(); 0;");
    await r.until('the switch', "!document.getElementById('session-ask-line').hidden");
    checks.theMenuSaysSo = await r.js(`${tick}.checked === false`);
    await r.js(`${tick}.click(); 0;`);
    await r.until('that it is on', `${tick}.checked`);
    // The tick is there at once; the request comes a moment later.
    for (const end = Date.now() + 10_000; sent.at(-1)?.[0] !== 'PUT' || sent.at(-1)[2]?.wanted !== true;) {
        if (Date.now() > end) throw new Error('the choice was never sent');
        await wait(25);
    }
    checks.turnsItOn = JSON.stringify(sent.at(-1)) === JSON.stringify(['PUT', 'session', { wanted: true }]);

    // It isn't time, the administrator turned it off, or nobody is signed in.
    due = false;
    askDays = 0;
    const s = await open();
    await s.talk(4);
    checks.theCoordinatorDecides = await s.js(`${box}.hidden`);
    await s.js("document.getElementById('settings-toggle').click(); 0;");
    checks.noSwitchWhenItIsOff = await s.js("new Promise((ok) => setTimeout(() => ok(document.getElementById('session-ask-line').hidden), 300))");
    const count = sent.length;
    const n = await open('/nobody');
    await n.talk(3);
    checks.nobodyIsntAsked = sent.length === count;

    // The numbers.
    const a = await open('/admin?tab=models');
    await a.until('the numbers', "document.querySelectorAll('#tab-models .data-table tbody tr').length === 4");
    const rows = await a.js("[...document.querySelectorAll('#tab-models .data-table tbody tr')].map((r) => [...r.cells].slice(2).map((c) => c.textContent).join('|'))");
    checks.eachVersionBesideTheOneBefore = JSON.stringify(rows) === JSON.stringify(['10|10%|10%|80%|+30 points good', 'Fewer than 5 people answered: no numbers', '10|50%|0%|50%|–', '5|0%|0%|100%|–']);
    checks.isText = await a.js("document.title !== 'owned' && !document.querySelector('main img')");
    for (const page of [p, q, r, s, n, a]) violations.push(...page.violations);
    checks.pagesFollowThePolicy = violations.length === 0;
    finish(checks, { violations });
});
