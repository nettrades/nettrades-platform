// =============================================================================
// FILE: launcher/test-e2e/web-reading.js
// PURPOSE:
//   Reading other people's conversations (#622) in a real browser window, with a
//   stand-in for the Coordinator. It checks that:
//     - an administrator says who, whose, why and how long before anything is
//       sent, and can end it;
//     - the page /reading shows what the person may read, with every version,
//       and the way to a copy only when it is allowed;
//     - what people wrote is shown as text, on a phone too;
//     - when the time is over, the page says so and shows nothing more.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:web-reading   (needs a display)
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const ID = (prefix, n) => `${prefix}_${String(n).repeat(26)}`;
const access = (n, more) => ({
    access_id: ID('acs', n), reader: `Ann ${EVIL}`, reason: `Audit 2026 ${EVIL}`, people: [`Mia ${EVIL}`], workspaces: [], first_day: null, last_day: null,
    may_download: false, given_by: 'Ada', given_at: '2026-12-20T10:00:00Z', ends_at: '2027-01-09T10:00:00Z', ...more,
});
const conversation = (n, more) => ({
    conversation_id: ID('cnv', n), principal_id: ID('prn', 1), title: `Hedges ${n} ${EVIL}`, person: `Mia ${EVIL}`, workspace: 'Research', agents: false, taken_off: false,
    created_at: '2026-12-01T10:00:00Z', changed_at: '2026-12-02T10:00:00Z', ...more,
});
const said = (number, parent, role, content, more) => ({ number, parent, role, content, state: 'complete', created_at: '2026-12-01T10:00:00Z', ...more });
let mine = [access(1, { may_download: true }), access(2, { people: [], workspaces: ['Research'] })];
let given = [];
let over = false;
const asked = [];

function answer({ method, url, pathname, body, json }) {
    const admin = '/admin/api/coordinator/';
    if (pathname === `${admin}conversation-access` || pathname.startsWith(`${admin}conversation-access/`)) {
        if (method !== 'GET') asked.push([method, pathname.slice(admin.length), body && JSON.parse(body)]);
        if (method === 'POST') given = [access(3, { may_download: true })];
        if (method === 'DELETE') given = [];
        return json({ access: given, max_days: 90, may_change: true });
    }
    if (pathname === `${admin}identity/people`) return json({ people: [{ principal_id: ID('prn', 1), name: `Mia ${EVIL}`, email: null }, { principal_id: ID('prn', 2), name: `Ann ${EVIL}`, email: null }] });
    if (pathname.startsWith(admin)) return json({ detail: 'no stand-in' }, 503);
    if (!pathname.startsWith('/ui/reading/')) return false;
    const path = url.slice('/ui/reading/conversation-access'.length);
    asked.push([method, path]);
    if (path === '/mine') return json({ access: mine });
    if (over) return json({ detail: 'there is no such access, or its time is over' }, 404);
    if (path.endsWith('/conversations')) return json({ conversations: [conversation(1), conversation(2, { taken_off: true })], next: 'more' });
    if (path.endsWith('/conversations?before=more')) return json({ conversations: [conversation(3, { agents: true })], next: null });
    if (path.endsWith('?before=3')) return json({ ...conversation(1), messages: [said(1, 0, 'user', `First ${EVIL}`, { instructions: 'Be brief', files: ['plan.pdf'] }), said(2, 1, 'assistant', 'One', { model: 'own', reasoning: 'Hm' })], earlier: false });
    return json({ ...conversation(1), messages: [said(3, 0, 'user', 'The question\n  in other words'), said(4, 3, 'assistant', `**Two** ${EVIL}`, { model: 'own', state: 'stopped' }), said(5, 3, 'assistant', 'Three')], earlier: true });
}

app.whenReady().then(async () => {
    const site = await webApp({
        '/admin': ['admin.html', { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' }], '/reading': ['reading.html', { user_name: `ann ${EVIL}` }],
    }, answer);
    const checks = {};
    const violations = [];
    const harmless = "!document.querySelector('.main img') && !window.hacked";
    const labelled = (where, text) => `[...${where}.querySelectorAll('button')].find((b) => b.textContent.includes(${JSON.stringify(text)}))`;

    // The administrator.
    let p = await visit(`${site.base}/admin?tab=conversations`);
    const box = "document.querySelector('.conversations-access')";
    const press = (what) => p.js(`${what}.click(); 0;`);
    await p.until('that nobody may', `${box}?.textContent.includes('Nobody may read them now.')`);
    await press(labelled(box, 'Allow somebody to read'));
    const form = `${box}.querySelector('form')`;
    await p.js(`${form}.querySelector('[name=reason]').value = 'Audit 2026'; 0;`);
    await press(labelled(form, 'Allow reading'));
    await p.until('who is missing', `${form}.textContent.includes('Choose the one person who may read.')`);
    const tick = (where, name) => `[...${where}.querySelectorAll('.conversations-ticks label')].find((l) => l.textContent.includes('${name}')).querySelector('input')`;
    await p.until('the people', `${form}.querySelectorAll('.conversations-ticks label').length === 2`);
    await press(tick(form, 'Ann'));
    await press(labelled(form, 'Allow reading'));
    await p.until('whose is missing', `${form}.textContent.includes('Choose whose conversations')`);
    checks.nothingIsSentBefore = !asked.some(([m]) => m === 'POST');
    const of = `${form}.querySelectorAll('details')[0]`;
    await p.js(`${of}.open = true; 0;`);
    await p.until('the people to read about', `${of}.querySelectorAll('.conversations-ticks label').length === 2`);
    await press(tick(of, 'Mia'));
    await press(`${form}.querySelector('[name=may_download]')`);
    await press(labelled(form, 'Allow reading'));
    await p.until('the access', `${box}.textContent.includes('Reason: Audit 2026 <img') && ${box}.textContent.includes('Conversations of Mia <img') && ${box}.textContent.includes('May download a copy')`);
    checks.adminTextIsText = await p.js(harmless);
    if (process.env.SHOTS) {
        await p.js(`${box}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        require('node:fs').writeFileSync(`${process.env.SHOTS}/access-admin.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await press(labelled(box, 'End now'));
    await p.until('that it is over', `${box}.textContent.includes('Nobody may read them now.')`);
    const body = { reader: ID('prn', 2), reason: 'Audit 2026', days: 14, people: [ID('prn', 1)], workspaces: [], first_day: null, last_day: null, may_download: true };
    checks.whatIsAsked = JSON.stringify(asked.map(([m, u, b]) => [m, u, b || null])) === JSON.stringify([['POST', 'conversation-access', body], ['DELETE', `conversation-access/${ID('acs', 3)}`, null]]);
    violations.push(...p.violations);
    p.win.destroy();
    asked.length = 0;

    // Who reads.
    p = await visit(`${site.base}/reading`);
    const page = "document.getElementById('reading')";
    await p.until('what they may read', `${page}.textContent.includes('What you may read') && ${page}.textContent.includes('in Research')`);
    await press(labelled(page, 'of Mia'));
    await p.until('the conversations', `${page}.querySelectorAll('.reading-list li').length === 2 && ${page}.textContent.includes('taken off their list')`);
    checks.aCopyWhenAllowed = await p.js(`${page}.querySelector('a[download]').getAttribute('href') === '/ui/reading/conversation-access/${ID('acs', 1)}/download'`);
    await press(labelled(page, 'Show more'));
    await p.until('all of them', `${page}.querySelectorAll('.reading-list li').length === 3 && !${labelled(page, 'Show more')}`);
    await press(labelled(page, 'Hedges 1'));
    await p.until('the messages', `${page}.querySelectorAll('.reading-message').length === 3`);
    checks.asItWasWritten = await p.js(`${harmless} && ${page}.textContent.includes('**Two** <img') && ${page}.textContent.includes('Stopped by the person') && ${page}.textContent.includes('Another version of 4') && getComputedStyle(${page}.querySelector('.reading-text')).whiteSpace.startsWith('pre-wrap')`);
    checks.theKeyboardIsThere = await p.js(`document.activeElement === ${page}.querySelector('h3')`);
    await press(labelled(page, 'Show earlier messages'));
    await p.until('the first ones', `${page}.querySelectorAll('.reading-message').length === 5 && !${labelled(page, 'Show earlier')}`);
    checks.allOfIt = await p.js(`['Instructions: Be brief', 'Files: plan.pdf', 'What the model thought', 'Another version of 1'].every((t) => ${page}.textContent.includes(t))`);
    p.win.setContentSize(390, 800);
    await p.js('new Promise((r) => setTimeout(r, 300))');
    checks.fitsAPhone = await p.js('document.documentElement.scrollWidth <= innerWidth');
    if (process.env.SHOTS) {
        await p.js('new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/reading-phone.png`, (await p.win.webContents.capturePage()).toPNG());
        p.win.setContentSize(1200, 850);
        await p.js('new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/reading.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    over = true;
    await press(labelled(page, 'All conversations'));
    await p.until('that the time is over', `${page}.textContent.includes('its time is over') && !${page}.querySelector('.reading-message')`);
    violations.push(...p.violations);
    p.win.destroy();

    over = false;
    mine = [access(2, { people: [], workspaces: ['Research'] })];
    p = await visit(`${site.base}/reading`);
    await p.until('the only one, at once', `${page}.querySelectorAll('.reading-list li').length === 2`);
    checks.noCopyOtherwise = await p.js(`!${page}.querySelector('a[download]') && !${labelled(page, 'What I may read')}`);
    violations.push(...p.violations);
    p.win.destroy();
    mine = [];
    p = await visit(`${site.base}/reading`);
    await p.until('that there is nothing', `${page}.textContent.includes('There is nothing that you may read')`);
    violations.push(...p.violations);
    p.win.destroy();

    checks.pagesFollowThePolicy = violations.length === 0;
    finish(checks, { violations });
});
