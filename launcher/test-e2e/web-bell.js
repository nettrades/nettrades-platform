// =============================================================================
// FILE: launcher/test-e2e/web-bell.js
// PURPOSE:
//   The bell on the Coordinator's web pages (static/bell.js, #272) in a real
//   browser window. It checks that:
//     - every page of somebody who is signed in shows how many are new;
//     - the list shows them as text, marks one or all as read, and leads to
//       the page that a notification is about, also to a tab of the console;
//     - a page that nobody uses says so when it asks again, and asks nothing
//       while the Coordinator is away but what it asked before;
//     - it closes with Escape and with a click beside it.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:web-bell   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI. With SHOTS=<folder> it also saves pictures.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const id = (n) => `ntf_${String(n).repeat(26)}`;
const all = [
    { notification_id: id(1), severity: 'critical', title: `NODE gpu ${EVIL} is offline`, body: 'It was last seen at noon.', link: '/admin?tab=nodes', read: false },
    { notification_id: id(2), severity: 'info', title: 'An expert has answered your question', body: '', link: '/experts', read: false },
    { notification_id: id(3), severity: 'warning', title: 'Something to know', body: `Two\nlines ${EVIL}`, link: null, read: false },
].map((n) => ({ created_at: '2026-12-26T10:00:00Z', ...n }));
let away = false;
let many = 0;
const questions = [];

function answer({ method, url, pathname, json }) {
    if (!pathname.startsWith('/ui/notifications')) return false;
    questions.push(`${method} ${url.slice('/ui/notifications'.length)}`);
    if (away) return json({ detail: 'the Coordinator is away' }, 503);
    const unread = many || all.filter((n) => !n.read).length;
    if (pathname.endsWith('/unread')) return json({ unread, again_in: 60 });
    if (method === 'GET') return json({ notifications: all, unread });
    for (const n of all) if (pathname.endsWith('/read-all') || pathname.includes(n.notification_id)) n.read = true;
    return json({});
}

const user = { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' };
const PAGES = {
    '/admin': ['admin.html', user], '/chat': ['index.html', user], '/nobody': ['index.html', {}],
    '/experts': ['experts.html', user], '/keys': ['keys.html', user], '/reading': ['reading.html', user], '/workspaces': ['workspaces.html', user],
    '/documents': ['documents.html', user],
};

app.whenReady().then(async () => {
    const site = await webApp(PAGES, answer);
    const checks = {};
    const violations = [];
    const count = "document.querySelector('.bell-count')";
    const list = "document.querySelector('.bell-list')";
    const entry = (text) => `[...${list}.querySelectorAll('li')].find((li) => li.textContent.includes('${text}'))`;
    const press = (p, what) => p.js(`${what}.click(); 0;`);
    const bell = "document.querySelector('.bell-button')";
    const done = (p) => { violations.push(...p.violations); p.win.destroy(); };

    checks.onEveryPage = true;
    for (const page of ['/experts', '/keys', '/reading', '/workspaces', '/documents', '/chat']) {
        const p = await visit(`${site.base}${page}`);
        await p.until(`the number on ${page}`, `${count}?.textContent === '3' && !${count}.hidden`);
        checks.onEveryPage &&= await p.js(`${bell}.getAttribute('aria-label') === 'Notifications, 3 new' && ${list}.hidden`);
        done(p);
    }
    let p = await visit(`${site.base}/nobody`);
    const before = questions.length;
    checks.notForNobody = await p.js("!document.querySelector('.bell') && new Promise((r) => setTimeout(() => r(true), 100))") && questions.length === before;
    done(p);

    p = await visit(`${site.base}/chat`);
    await p.until('the number', `${count}?.textContent === '3'`);
    checks.usedAtFirst = questions.at(-1) === 'GET /unread';
    const again = () => p.js("document.dispatchEvent(new Event('visibilitychange')); new Promise((r) => setTimeout(r, 150))");
    await again();
    checks.saysThatNobodyUsesIt = questions.at(-1) === 'GET /unread?idle=true';
    await p.js("document.dispatchEvent(new Event('pointerdown')); 0;");
    await again();
    checks.saysThatSomebodyDoes = questions.at(-1) === 'GET /unread';
    many = 100;
    await again();
    checks.countsNoFurther = await p.js(`${count}.textContent === '99+'`);
    many = 0;
    await again();
    away = true;
    await again();
    checks.keepsTheLastNumber = await p.js(`${count}.textContent === '3'`);
    await press(p, bell);
    await p.until('that it can not be shown', `${list}.textContent.includes("can't be shown right now")`);
    away = false;
    await press(p, bell);
    await press(p, bell);
    await p.until('the list', `${list}.querySelectorAll('li.new').length === 3`);
    checks.isText = await p.js(`document.title !== 'owned' && !${list}.querySelector('img, script') && ${entry('gpu')}.textContent.includes('🔴 NODE gpu <img') && ${entry('Something')}.textContent.includes('⚠️')`);
    if (process.env.SHOTS) {
        await new Promise((r) => setTimeout(r, 900));
        fs.writeFileSync(path.join(process.env.SHOTS, 'bell.png'), (await p.win.webContents.capturePage()).toPNG());
    }
    await press(p, `${entry('Something')}.querySelector('button')`);
    await p.until('that one is read', `${count}.textContent === '2' && !!${entry('Something')}.querySelector('div')`);
    await p.js("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); 0;");
    checks.escapeCloses = await p.js(`${list}.hidden && document.activeElement === ${bell}`);
    await press(p, bell);
    await p.js('document.body.click(); 0;');
    checks.aClickBesideItCloses = await p.js(`${list}.hidden && ${bell}.getAttribute('aria-expanded') === 'false'`);

    // To the page that it is about.
    await press(p, bell);
    await p.until('the list again', `!!${entry('gpu')}`);
    await press(p, `${entry('gpu')}.querySelector('a')`);
    await p.until('the console, with the tab open', "location.pathname === '/admin' && document.getElementById('tab-nodes')?.classList.contains('active')");
    await p.until('one less', `${count}?.textContent === '1'`);
    checks.readByFollowing = questions.includes(`POST /${id(1)}/read`);
    await press(p, bell);
    await p.until('the way to read all', `!!${list}.querySelector('.bell-all')`);
    await press(p, `${list}.querySelector('.bell-all')`);
    await p.until('that all are read', `${count}.hidden && !${list}.querySelector('li.new') && !${list}.querySelector('.bell-all')`);
    if (process.env.SHOTS) {
        await new Promise((r) => setTimeout(r, 900));
        fs.writeFileSync(path.join(process.env.SHOTS, 'bell-admin.png'), (await p.win.webContents.capturePage()).toPNG());
    }
    done(p);

    checks.pagesFollowThePolicy = violations.length === 0;
    finish(checks, { violations });
});
