// =============================================================================
// FILE: launcher/test-e2e/web-documents.js
// PURPOSE:
//   Answers from the documents of a workspace (#281) in a real browser
//   window: the page /documents (static/documents.js) and what the chat shows
//   of them (static/chat.js, static/sources.js). It checks that:
//     - a person adds documents, sees how far each one is, in words, and why
//       one can't be used; opens them and deletes them after a question;
//     - the page follows the workspace that the person chooses;
//     - the chat asks for the documents only when the person turned them on,
//       and never of the agents;
//     - the numbers in an answer open their passage. A number that has no
//       passage, and one in code, stays as it is;
//     - names and passages are shown as text, and this browser doesn't keep
//       what the passages say.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:web-documents   (needs a display). test/screens.test.js
//   runs it on a virtual one, also on CI. With SHOTS=<folder> it also saves
//   pictures.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const FIRST = 'wsp_first';
const SECOND = 'wsp_second';
const me = { workspaces: { [FIRST]: 'member', [SECOND]: 'member' }, workspace_names: { [FIRST]: 'Research', [SECOND]: `Sales ${EVIL}` }, default_workspace_id: FIRST };
const doc = (n, more) => ({ file_id: `fil_${n}`, name: `${n}.pdf`, size: 3_000_000, state: 'ready', reason: null, without_text: 0, cut: false, created_at: '2026-12-20T10:00:00Z', created_by_name: 'Mia', ...more });
const documents = {
    [FIRST]: [
        doc('new', { state: 'waiting' }),
        doc('scan', { name: `Plan ${EVIL}.pdf`, without_text: 2 }),
        doc('locked', { state: 'failed', reason: 'it needs a password', size: 900 }),
    ],
    [SECOND]: [],
};
const older = doc('older');
const calls = []; // of the page /documents: [method, path, workspace]
const questions = [];

const SOURCES = [
    { number: 1, file_id: 'fil_handbook', name: 'Handbook.pdf', page: 12, heading: 'Leave', text: `Thirty days a year. ${EVIL}` },
    { number: 2, file_id: 'fil_notes', name: `Notes ${EVIL}.txt`, page: null, heading: null, text: 'The secret passage.' },
];

function answer({ method, url, pathname, body, json, stream, req }) {
    if (pathname === '/ui/models') return json({ default_model: 'local', data: [{ id: 'local' }] });
    if (pathname === '/ui/experts/identity/me' || pathname === '/ui/documents/identity/me') return json(me);
    if (pathname === '/ui/chat') {
        const asked = JSON.parse(body);
        questions.push(asked);
        const res = stream();
        const write = (piece) => res.write(`data: ${JSON.stringify(piece)}\n\n`);
        const nothing = asked.messages.at(-1).content === 'Nothing?';
        if (asked.documents) write({ nettrades: { sources: nothing ? [] : SOURCES } });
        write({ model: 'local', choices: [{ delta: { content: 'Thirty days [1], says [2] and not [7].\n\n`list[1]`' } }] });
        res.end('data: [DONE]\n\n');
        return undefined;
    }
    if (!pathname.startsWith('/ui/documents/')) return false;
    const workspace = req.headers['x-nettrades-workspace'];
    calls.push([method, url.slice('/ui/documents/'.length), workspace]);
    const here = documents[workspace] || [];
    if (method === 'PUT') {
        const name = new URL(url, 'http://x').searchParams.get('name');
        if (name === 'song.mp3') return json({ detail: `this kind of file can't be read ${EVIL}` }, 415);
        here.unshift(doc('added', { name, size: body.length, state: 'waiting' }));
        return json({ file_id: 'fil_added' }, 201);
    }
    if (method === 'DELETE') { here.splice(here.findIndex((d) => pathname.endsWith(d.file_id)), 1); return json({}); }
    const more = workspace === FIRST && url.includes('before=');
    return json(more ? { documents: [older], next: null } : { documents: here, next: workspace === FIRST ? 'fil_locked' : null });
}

const user = { user_name: `ada ${EVIL}` };

app.whenReady().then(async () => {
    const site = await webApp({ '/documents': ['documents.html', user], '/chat': ['index.html', user] }, answer);
    const checks = {};
    const violations = [];
    const harmless = "document.title !== 'owned' && !document.querySelector('main img, main script')";
    const picture = async (p, name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 400))');
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };

    // The page of the documents.
    let p = await visit(`${site.base}/documents`);
    const row = (words) => `[...document.querySelectorAll('tbody tr')].find((r) => r.textContent.includes(${JSON.stringify(words)}))`;
    const says = (words) => `document.querySelector('.documents-told').textContent.includes(${JSON.stringify(words)})`;
    const button = (words) => `[...document.querySelectorAll('button')].find((b) => b.textContent === '${words}')`;
    const state = (words) => p.js(`${row(words)}.children[1].textContent`);
    await p.until('the documents', "document.querySelectorAll('tbody tr').length === 3");
    checks.namesAreText = await p.js(harmless);
    checks.howFarEachIs = await state('new.pdf') === 'Is being read…'
        && await state('Plan') === 'Ready2 pages have no text, such as a scan'
        && await state('locked') === "Can't be used: it needs a password";
    checks.theSizeForPeople = await p.js(`${row('new.pdf')}.textContent.includes('2.9 MB') && ${row('locked')}.textContent.includes('1 KB')`);
    checks.oneCanBeOpened = await p.js(`${row('new.pdf')}.querySelector('a').getAttribute('href') === '/ui/documents/content/fil_new?workspace=${FIRST}'`);
    checks.saysNothingIsMissing = await p.js("[...document.querySelectorAll('#page p')].find((e) => e.textContent.startsWith('There are no documents')).offsetHeight === 0");
    await picture(p, 'documents.png');
    documents[FIRST][0].state = 'ready';
    await p.until('that it is ready, without a click', `${row('new.pdf')}.children[1].textContent === 'Ready'`);
    checks.looksAgainByItself = true;
    await p.js(`${button('Show more')}.click(); 0;`);
    await p.until('the older one', row('older.pdf'));
    checks.theRestOnRequest = await p.js(`document.querySelectorAll('tbody tr').length === 4 && ${button('Show more')}.offsetHeight === 0`);

    // Two files, as if they were dropped there.
    await p.js(`(() => {
        const files = new DataTransfer();
        files.items.add(new File(['Hello'], 'Price list.txt'));
        files.items.add(new File(['x'], 'song.mp3'));
        document.querySelector('.documents-drop').dispatchEvent(new DragEvent('drop', { dataTransfer: files, cancelable: true }));
    })(); 0;`);
    await p.until('the new document', row('Price list.txt'));
    await p.until('why the other was not added', says("song.mp3 was not added: this kind of file can't be read <img"));
    checks.addedToThisWorkspace = calls.some(([m, u, w]) => m === 'PUT' && u === 'upload?name=Price%20list.txt' && w === FIRST) && await p.js(harmless);

    // Deleting asks first.
    const remove = () => p.js(`${row('Price list.txt')}.querySelector('button').click(); 0;`);
    await remove();
    checks.asksBeforeItDeletes = !calls.some(([m]) => m === 'DELETE');
    await p.js('window.confirm = () => true; 0;');
    await remove();
    await p.until('that it is gone', `!${row('Price list.txt')}`);
    checks.deleted = calls.some(([m, u]) => m === 'DELETE' && u === 'files/fil_added');

    // The other workspace.
    await p.js(`(() => { const s = document.querySelector('.card-head select'); s.value = '${SECOND}'; s.dispatchEvent(new Event('change')); })(); 0;`);
    await p.until('that it has none', "[...document.querySelectorAll('#page p')].find((e) => e.textContent.startsWith('There are no documents')).offsetHeight > 0");
    checks.theOtherWorkspace = calls.at(-1)[2] === SECOND && await p.js("!document.querySelector('tbody tr') && localStorage.getItem('nettrades-workspace') === 'wsp_second'");
    await p.js(`localStorage.setItem('nettrades-workspace', '${FIRST}'); 0;`);
    violations.push(...p.violations);
    p.win.destroy();

    // The chat.
    p = await visit(`${site.base}/chat`);
    const turnOn = "document.getElementById('documents-btn')";
    const menu = "document.getElementById('model-select')";
    const last = "[...document.querySelectorAll('.message.assistant')].at(-1)";
    const ask = async (words) => {
        const before = await p.js("document.querySelectorAll('.message').length");
        await p.js(`(() => { const box = document.getElementById('message-input'); box.value = '${words}'; box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true })); })(); 0;`);
        await p.until('the answer', `document.querySelectorAll('.message').length === ${before + 2} && ${last}.querySelector('code') && document.getElementById('send-btn').title === 'Send'`);
        return questions.at(-1);
    };
    const choose = (value) => p.js(`${menu}.value = '${value}'; ${menu}.dispatchEvent(new Event('change')); 0;`);
    await p.until('the switch', `${turnOn}.offsetHeight > 0 && ${menu}.options.length > 0`);
    checks.wayToThePage = await p.js("document.getElementById('documents-link').offsetHeight > 0");
    checks.offAtFirst = (await ask('How long?')).documents === undefined
        && await p.js(`${turnOn}.getAttribute('aria-pressed') === 'false' && !document.querySelector('.sources, .source-number')`);
    await p.js(`${turnOn}.click(); 0;`);
    checks.onWhenThePersonWants = (await ask('How long?')).documents === true && await p.js(`${turnOn}.getAttribute('aria-pressed') === 'true'`);
    checks.onlyWhatHasAPassageOpensOne = await p.js(`[...${last}.querySelectorAll('.source-number')].map((b) => b.textContent).join() === '[1],[2]' && ${last}.querySelector('.content').textContent.includes('not [7]') && ${last}.querySelector('code').textContent === 'list[1]'`);
    checks.whereItComesFrom = await p.js(`[...${last}.querySelectorAll('.sources summary')].map((s) => s.textContent)[0] === '[1] Handbook.pdf, page 12, Leave' && ${harmless}`);
    checks.closedAtFirst = await p.js(`!${last}.querySelector('details[open]')`);
    await p.js(`${last}.querySelectorAll('.source-number')[0].click(); 0;`);
    checks.theNumberOpensItsPassage = await p.js(`(() => { const [one, two] = ${last}.querySelectorAll('.sources details'); return one.open && !two.open && document.activeElement === one.querySelector('summary') && one.querySelector('blockquote').textContent.startsWith('Thirty days a year.'); })()`);
    checks.theDocumentCanBeOpened = await p.js(`${last}.querySelector('.sources a').getAttribute('href') === '/ui/documents/content/fil_handbook?workspace=${FIRST}'`);
    await picture(p, 'chat-sources.png');
    p.win.setContentSize(390, 780);
    await p.until('the narrow page', 'innerWidth < 500');
    checks.fitsAPhone = await p.js('document.documentElement.scrollWidth <= innerWidth');
    checks.nothingCoversAnother = await p.js(`(() => {
        const boxes = [...document.querySelectorAll('.header :is(button, select, h1, a)')].filter((e) => e.checkVisibility()).map((e) => e.getBoundingClientRect());
        return boxes.length > 5 && boxes.every((a, n) => a.left >= 0 && a.right <= innerWidth && boxes.slice(n + 1).every((b) => a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top));
    })()`);
    await picture(p, 'chat-sources-narrow.png');
    p.win.setContentSize(1000, 700);
    await ask('Nothing?');
    checks.saysThatNothingWasFound = await p.js(`${last}.querySelector('.sources').textContent === 'No passage of the documents has to do with this question.' && !${last}.querySelector('.source-number')`);

    // The agents look things up by themselves.
    await choose('agents');
    checks.notOfTheAgents = await p.js(`${turnOn}.offsetHeight === 0`) && (await ask('And you?')).documents === undefined;
    await choose('');
    checks.theChoiceComesBack = await p.js(`${turnOn}.getAttribute('aria-pressed') === 'true'`);

    // What this browser keeps.
    const kept = await p.js("localStorage.getItem('nettrades-conv')");
    checks.keepsNoPassage = kept.includes('Handbook.pdf') && !kept.includes('Thirty days a year') && !kept.includes('secret passage');
    await p.win.loadURL(`${site.base}/chat`);
    await p.until('the conversation again', "document.querySelectorAll('.source-number').length === 2");
    checks.theSourcesAreStillNamed = await p.js(`document.querySelector('.sources summary').textContent.startsWith('[1] Handbook.pdf') && !document.querySelector('.sources blockquote') && ${harmless}`);
    violations.push(...p.violations);
    checks.pagesFollowThePolicy = violations.length === 0;
    finish(checks, { violations });
});
