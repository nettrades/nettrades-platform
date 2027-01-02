// =============================================================================
// FILE: launcher/test-e2e/web-experts.js
// PURPOSE:
//   Questions to the organisation's experts (#238) in a real browser window:
//   the form and its result in the chat, the page /experts, and the
//   administrator's panel. The stand-in for the app (web-app.js) behaves like
//   the Coordinator's /reviews with one asker (Mia) and one expert (Rita),
//   and its names and texts contain HTML. It checks that:
//     - a person asks from the chat, and is told before that who will see it;
//     - the state and the answer appear in the same conversation, also after
//       the page was opened again;
//     - what an expert answered to a similar question before is shown under a
//       question, closed, and this browser doesn't keep it;
//     - a person says whether an answer helped, and why not;
//     - an expert confirms, corrects, answers, takes and passes on;
//     - an expert says which of two answers is better, and isn't told whose they are;
//     - the administrator adds a subject and finds an expert by name;
//     - everything is shown as text, under the app's policy.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:web-experts   (needs a display). test/screens.test.js
//   runs it on a virtual one, also on CI. With SHOTS=<folder> it also saves
//   pictures of the pages there.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const FIELD = `fld_${'0'.repeat(26)}`;
const REQUEST = `req_${'a'.repeat(32)}`;
const RITA = `prn_${'1'.repeat(26)}`;
const items = [];
let fields = [{ field_id: FIELD, name: `Contracts ${EVIL}`, about: 'Not taxes', reviewers: 0, waiting: 0 }];
let experts = [];
let refuseRatings = false;
let pairs = [];        // answers of a new model and of the one in use
let expert = false;     // whether the person at the browser is Rita
let workspaces = { wsp_a: 'Default' };
let known = [];         // what experts answered before
const inWorkspace = []; // of each request of the chat
const searched = [];    // [body, workspace]
const sent = [];        // [method, path, body]

const review = (more) => ({
    item_id: `rev_${String(items.length).padStart(26, '0')}`, field_id: FIELD, field: `Contracts ${EVIL}`, state: 'waiting',
    question: `Is it valid? ${EVIL}`, ai_answer: '', model: '', note: '', special_category: false, training_consent: null, objected_at: null, expert_objected_at: null, share: false, my_rating: null,
    asked_by_name: `Mia ${EVIL}`, assigned_to_name: '', answered_by_name: '', due_at: null, verdict: null, answer: '', created_at: '2026-12-26T10:00:00Z', ...more,
});
const taken = { state: 'asked', assigned_to_name: `Rita ${EVIL}`, due_at: '2026-12-26T14:00:00Z' };

function ofPeople(method, where, query, body, json) {
    if (where === 'identity/me') return json({ workspaces: Object.fromEntries(Object.keys(workspaces).map((id) => [id, id === 'wsp_a' ? 'admin' : 'member'])), workspace_names: workspaces, default_workspace_id: 'wsp_a' });
    if (where === 'review-fields') return json({ fields });
    if (where === 'knowledge/search') return json({ found: known });
    if (where === 'reviews/me') {
        if (!expert) return json({ detail: "you don't answer for any subject" }, 404);
        return json({ capacity: 5, away_until: null, fields: fields.map((f) => ({ ...f, ratings: 12, helpful_percent: 75 })) });
    }
    if (where === 'reviews' && method === 'POST') {
        items.push(review({ ...body, ...taken }));
        return json(items.at(-1), 201);
    }
    if (where === 'reviews') {
        const has = { asked: () => true, assigned: (i) => i.state === 'asked', waiting: (i) => i.state === 'waiting', answered: (i) => i.state === 'answered' }[query.get('list')];
        const found = items.filter(has);
        const start = query.get('after') ? found.findIndex((i) => i.item_id === query.get('after')) + 1 : 0;
        const page = found.slice(start, start + 20);
        return json({ reviews: page, next: found.length > start + 20 ? page.at(-1).item_id : null });
    }
    if (where === 'reviews/comparisons') return json({ left: pairs.length, pairs });
    if (where.startsWith('reviews/comparisons/')) {
        pairs = pairs.filter((p) => !where.endsWith(`/${p.name}/${p.item_id}`));
        return json({}, 204);
    }
    if (where.startsWith('ratings/')) return refuseRatings ? json({ detail: 'no such answer' }, 404) : json({});
    const [, id, what] = where.split('/');
    const at = items.findIndex((i) => i.item_id === id);
    if (at < 0) return json({ detail: 'no such question' }, 404);
    if (method === 'GET') return json(items[at]);
    if (method === 'DELETE') return json(items.splice(at, 1)[0]);
    if (what === 'claim') Object.assign(items[at], taken);
    if (what === 'pass') Object.assign(items[at], { state: 'waiting', assigned_to_name: '' });
    if (what === 'withdraw') items[at].state = 'withdrawn';
    if (what === 'training') Object.assign(items[at], { training_consent: body.consent, [expert ? 'expert_objected_at' : 'objected_at']: body.objects ? '2026-12-26T15:00:00Z' : null });
    if (what === 'sharing') items[at].share = body.share;
    if (what === 'answer') Object.assign(items[at], { state: 'answered', answered_by_name: `Rita ${EVIL}`, verdict: body.verdict, answer: body.answer });
    return json(items[at]);
}

function admin(method, where, query, body, json) {
    if (where === 'ratings/models') return json({ models: [{ model: EVIL, rated: 8, helpful: 6, reasons: { outdated: 2 } }] });
    if (where === 'model-rules') return json({ detail: 'not in this test' }, 503);
    if (where === 'identity/people') return json({ people: 'rita'.startsWith(query.get('q')) ? [{ principal_id: RITA, name: `Rita ${EVIL}`, email: 'rita@example.org' }] : [] });
    if (where === 'review-fields/overview') return json({ fields: fields.map((f) => ({ ...f, reviewers: f.field_id === FIELD ? experts.length : 0 })) });
    if (where === 'review-fields') {
        if (fields.some((f) => f.name === body.name)) return json({ detail: 'there is a subject with this name already' }, 409);
        fields.push({ ...body, field_id: `fld_${'2'.repeat(26)}`, reviewers: 0, waiting: 0 });
        return json({}, 201);
    }
    if (/reviewers$/.test(where)) return json({ reviewers: experts });
    if (/reviewers\/prn_/.test(where)) {
        experts = method === 'PUT' ? [{ principal_id: RITA, name: `Rita ${EVIL}`, capacity: 5, open: 1, away_until: null, active: true, ratings: 3, helpful_percent: null }] : [];
        return json({});
    }
    fields = fields.filter((f) => !where.endsWith(f.field_id));
    return json({});
}

function answer({ method, url, pathname, body, json, stream, res, req }) {
    if (['/ui/chat', '/ui/models'].includes(pathname)) inWorkspace.push(`${pathname} ${req.headers['x-nettrades-workspace'] || 'none'}`);
    const query = new URL(url, 'http://x').searchParams;
    const data = body && !pathname.startsWith('/ui/chat') ? JSON.parse(body) : undefined;
    for (const [start, handle] of [['/ui/experts/', ofPeople], ['/admin/api/coordinator/', admin]]) {
        if (!pathname.startsWith(start)) continue;
        const where = pathname.slice(start.length);
        if (where === 'knowledge/search') searched.push([data, req.headers['x-nettrades-workspace'] || 'none']);
        else if (method !== 'GET') sent.push([method, where, data]);
        return handle(method, where, query, data, json);
    }
    if (pathname === '/ui/health') return json({ status: 'ok' });
    if (pathname === '/ui/models') return json({ default_model: 'acme', data: [{ id: 'acme' }] });
    if (pathname === '/admin/api/operational-mode') return json({ mode: 'sovereign', name: 'x', connected: { marketplace: [], external: [] } });
    if (pathname === '/ui/chat') {
        res.setHeader('X-Request-Id', REQUEST);
        stream().write(`data: ${JSON.stringify({ model: 'acme', choices: [{ delta: { content: '**Yes**, it is.' } }] })}\n\n`);
        return res.end('data: [DONE]\n\n');
    }
    return false;
}

app.whenReady().then(async () => {
    const site = await webApp({
        '/chat': ['index.html', { user_name: 'Mia' }], '/experts': ['experts.html', { user_name: 'Mia' }],
        '/admin': ['admin.html', { user_name: 'Ada', is_admin: 'yes' }], '/nobody': ['index.html', {}],
    }, answer);
    const checks = {};
    const elsewhere = [];
    const violations = [];
    const prepare = (win) => win.webContents.session.webRequest.onBeforeRequest((d, go) => {
        if (!d.url.startsWith(`${site.base}/`) && !/^(data|blob|devtools):/.test(d.url)) elsewhere.push(d.url);
        go({});
    });
    const harmless = "document.title !== 'owned' && !document.querySelector('main img, main script, dialog img, aside img')";
    const shot = async (p, name) => {
        if (!process.env.SHOTS) return;
        await new Promise((r) => setTimeout(r, 600)); // until it is painted
        await p.win.webContents.capturePage();
        fs.writeFileSync(path.join(process.env.SHOTS, `${name}.png`), (await p.win.webContents.capturePage()).toPNG());
    };
    const press = (p, text, within = 'document') => p.js(`(() => {
        const b = [...${within}.querySelectorAll('button')].find((x) => x.textContent === ${JSON.stringify(text)} && x.offsetParent);
        if (!b) throw new Error('no button ' + ${JSON.stringify(text)});
        b.click();
    })(); 0;`);
    const says = (what, text) => `document.querySelector('${what}')?.textContent.includes(${JSON.stringify(text)})`;

    // ── In the chat ──
    let p = await visit(`${site.base}/nobody`, { prepare });
    await p.until('the page', "document.getElementById('status-text').textContent === 'Online'");
    checks.nobodyIsNotOfferedIt = await p.js("document.getElementById('experts-link').hidden && document.getElementById('workspaces-link').hidden");
    violations.push(...p.violations);
    p.win.destroy();

    p = await visit(`${site.base}/chat`, { prepare });
    await p.until('the page', "document.getElementById('status-text').textContent === 'Online'");
    await p.js(`document.getElementById('message-input').value = ${JSON.stringify(`Is it valid? ${EVIL}`)}; document.getElementById('send-btn').click(); 0;`);
    await p.until('the answer', "document.querySelector('.message.assistant strong')");
    await p.until('its end', "document.getElementById('send-btn').title === 'Send'");
    checks.whoManagesAWorkspaceFindsThePage = await p.js("!document.getElementById('workspaces-link').hidden");
    // Did it help?
    const thumb = (title) => p.js(`document.querySelector(${JSON.stringify(`.message.assistant [title="${title}"]`)}).click(); 0;`);
    const pressed = (text) => `[...document.querySelectorAll('.rating [aria-pressed=true]')].map((b) => b.textContent).join() === ${JSON.stringify(text)} && !document.querySelector('.thumb').disabled`;
    refuseRatings = true;
    await thumb("It didn't help");
    await p.until('why it is not saved', says('.rating .expert-failed', 'Not saved: no such answer.'));
    checks.aRatingThatFailedIsNotShown = await p.js(pressed(''));
    refuseRatings = false;
    sent.length = 0;
    await thumb("It didn't help");
    await p.until('the rating', pressed('👎'));
    await shot(p, 'rating');
    await press(p, 'Out of date');
    await p.until('the reason', pressed('👎,Out of date'));
    await p.win.loadURL(`${site.base}/chat`);
    await p.until('the rating again', pressed('👎,Out of date'));
    await thumb('It helped');
    await p.until('the other one', pressed('👍'));
    await thumb('It helped');
    await p.until('none', pressed(''));
    checks.onlyTheRatingIsSent = JSON.stringify(sent.map((s) => s[2])) === JSON.stringify([{ helpful: false }, { helpful: false, reason: 'outdated' }, { helpful: true }, { helpful: null }])
        && sent.every((s) => s[0] === 'PUT' && s[1] === `ratings/answers/${REQUEST}`);
    sent.length = 0;
    const askAbout = (who) => p.js(`document.querySelector('.message.${who} [title="Ask an expert"]').click(); 0;`);
    await askAbout('assistant');
    await p.until('the form', "document.querySelector('dialog[open]')");
    checks.theQuestionIsFilledIn = await p.js(`document.querySelector('dialog textarea').value === ${JSON.stringify(`Is it valid? ${EVIL}`)}`);
    checks.whoSeesItIsSaidFirst = await p.js(says('.expert-seen', 'Who sees it: the experts for Contracts'));
    checks.oneWorkspaceIsNotAsked = await p.js("document.querySelectorAll('dialog select').length === 1");
    checks.theFormIsText = await p.js(harmless);
    await shot(p, 'form');
    await press(p, 'Cancel');
    await p.until('no form', "!document.querySelector('dialog')");
    checks.cancelSendsNothing = sent.length === 0;
    checks.nothingKnownShowsNothing = searched.length === 1 && await p.js("!document.querySelector('.expert-outcome')");

    checks.oneWorkspaceHasNoMenu = inWorkspace.every((r) => r.endsWith(' none'));
    workspaces = { wsp_a: 'Default', wsp_b: 'Research' };
    await askAbout('assistant');
    await p.until('the form', "document.querySelectorAll('dialog[open] select').length === 2");
    await p.js("document.querySelectorAll('dialog textarea')[1].value = 'The last line?'; 0;");
    checks.whoFindsItIsSaidFirst = await p.js(says('.expert-seen', 'Once it is answered, everybody in the workspace Default can find it.'));
    await p.js("document.querySelector('dialog .expert-tick input').click(); 0;"); // it is sensitive
    checks.sensitiveIsNotShared = await p.js("(() => { const s = document.querySelectorAll('dialog .expert-tick input')[1]; return s.disabled && !s.checked && !document.querySelector('.expert-seen').textContent.includes('can find it'); })()");
    await p.js("document.querySelector('dialog .expert-tick input').click(); 0;");
    await press(p, 'Ask');
    await p.until('what became of it', says('.message.assistant .expert-outcome', 'Rita'));
    checks.whatIsSent = JSON.stringify(sent) === JSON.stringify([['POST', 'reviews', {
        field_id: FIELD, question: `Is it valid? ${EVIL}`, ai_answer: '**Yes**, it is.', model: 'acme', note: 'The last line?', special_category: false, training_consent: null, share: true,
    }]]);
    checks.askedOnce = await p.js("!document.querySelector('.message.assistant [title=\"Ask an expert\"]') && !!document.querySelector('.message.user [title=\"Ask an expert\"]')");

    Object.assign(items[0], { state: 'answered', answered_by_name: `Rita ${EVIL}`, verdict: 'correct', answer: `No, *never*. ${EVIL}` });
    await p.win.loadURL(`${site.base}/chat`);
    await p.until("the expert's answer", "document.querySelector('.expert-outcome.correct em')?.textContent === 'never'");
    checks.theAnswerIsText = await p.js(harmless);
    await shot(p, 'chat');
    // Now this person is in two workspaces, so the chat has a menu for them.
    const menu = "document.getElementById('workspace-select')";
    checks.theDefaultWorkspaceIsFirst = await p.js(`!${menu}.hidden && ${menu}.value === 'wsp_a' && [...${menu}.options].map((o) => o.text).join() === 'Default,Research'`);
    known = [{ source: 'review', source_id: `rev_${'9'.repeat(26)}`, mine: false, my_rating: true, question: `May we? ${EVIL}`, answer: `Only *here*. ${EVIL}`, author_name: `Rita ${EVIL}`, made_at: '2026-12-01T10:00:00Z', score: 0.9 }];
    await p.js(`${menu}.value = 'wsp_b'; ${menu}.dispatchEvent(new Event('change')); document.getElementById('message-input').value = 'And here?'; document.getElementById('send-btn').click(); 0;`);
    await p.until('the second answer', "document.querySelectorAll('.message.assistant strong').length === 2 && document.getElementById('send-btn').title === 'Send'");
    await p.until('what was answered before', says('.message.user:nth-last-child(2) .expert-outcome', 'An expert answered a similar question before'));
    checks.itIsClosedAndText = await p.js(`!document.querySelector('.expert-outcome details').open && document.querySelector('.expert-outcome details em').textContent === 'here' && ${harmless}`);
    checks.theWorkspaceIsSearched = JSON.stringify(searched.at(-1)) === JSON.stringify([{ question: 'And here?' }, 'wsp_b']);
    checks.theBrowserDoesNotKeepIt = await p.js("!JSON.stringify(localStorage).includes('May we?')");
    await p.js("document.querySelector('.expert-outcome details').open = true; 0;");
    await shot(p, 'before');
    checks.anExpertsAnswerIsRated = await p.js("document.querySelector('.expert-outcome details .thumb[title=\"It helped\"]').getAttribute('aria-pressed') === 'true'");
    checks.theChosenWorkspaceIsAsked = inWorkspace.slice(-2).sort().join() === '/ui/chat wsp_b,/ui/models wsp_b';
    await p.win.loadURL(`${site.base}/chat`);
    await p.until('the choice again', `${menu}.value === 'wsp_b'`);
    violations.push(...p.violations);
    p.win.destroy();

    // ── What a person asked ──
    p = await visit(`${site.base}/experts`, { prepare });
    await p.until('the question', "document.querySelector('.expert-card')");
    checks.onlyTheirQuestions = await p.js("[...document.querySelectorAll('#tabs button')].map((b) => b.textContent).join() === 'My questions'");
    await p.js("document.querySelectorAll('.expert-tick input')[0].click(); 0;");
    await p.until('that it is saved', says('#said', 'Saved.'));
    checks.sharingIsTakenBack = JSON.stringify(sent.at(-1)) === JSON.stringify(['PUT', `reviews/${items[0].item_id}/sharing`, { share: false }]);
    await p.js("document.getElementById('said').textContent = ''; document.querySelectorAll('.expert-tick input')[1].click(); 0;");
    await p.until('that it is saved', says('#said', 'Saved.'));
    checks.consentIsSent = JSON.stringify(sent.at(-1)) === JSON.stringify(['PUT', `reviews/${items[0].item_id}/training`, { consent: true, objects: false }]);
    const kept = items.length;
    await press(p, 'Delete');
    checks.deleteAsksFirst = items.length === kept;
    await p.js('window.confirm = () => true; 0;');
    await press(p, 'Delete');
    await p.until('an empty list', says('#page', 'You have asked nothing yet.'));
    violations.push(...p.violations);
    p.win.destroy();

    // ── What an expert does ──
    expert = true;
    items.push(review({ ...taken, ai_answer: 'It **is**.', model: 'acme', special_category: true, note: EVIL }));
    items.push(review(taken));
    items.push(review({}));
    for (let i = 0; i < 22; i++) items.push(review({ state: 'answered', verdict: 'answer', answer: 'Yes', answered_by_name: 'Rita' }));
    p = await visit(`${site.base}/experts`, { prepare });
    await p.until('two questions', "document.querySelectorAll('article').length === 2");
    checks.theExpertSeesTheirRatings = await p.js(says('details.expert-card', '75% of 12 ratings say that your answers helped'));
    checks.theExpertsLists = await p.js("[...document.querySelectorAll('#tabs button')].map((b) => b.textContent).join() === 'To answer,Free to take,My questions,My answers'");
    checks.sensitiveIsSaid = await p.js(says('article', 'It has sensitive personal data'));
    checks.theirTextsAreText = await p.js(harmless);
    await shot(p, 'expert');
    await press(p, 'Correct it');
    checks.theAnswerCanBeEdited = await p.js("document.querySelector('article textarea').value === 'It **is**.'");
    await press(p, 'Back');
    await press(p, 'It is right');
    await p.until('one question less', "document.querySelectorAll('article').length === 1");
    checks.confirmed = items[0].verdict === 'approve';
    await p.js("document.querySelector('article textarea').value = 'Since 2020.'; 0;");
    await press(p, 'Send the answer');
    await p.until('nothing left', says('#page', 'You have nothing to answer now.'));
    checks.answered = items[1].verdict === 'answer' && items[1].answer === 'Since 2020.';
    await press(p, 'Free to take');
    await p.until('the free one', "document.querySelector('article')");
    await press(p, 'Answer this one');
    await p.until('that they have it', "document.querySelector('#tabs [aria-current=true]').textContent === 'To answer' && document.querySelector('article textarea')");
    await press(p, 'Pass on');
    await p.until('that it is passed on', says('#said', 'The next expert is asked.'));
    await press(p, 'My answers');
    await p.until('the first page', "document.querySelectorAll('article').length === 20");
    await press(p, 'Show more');
    await p.until('the rest', "document.querySelectorAll('article').length === 24");
    await p.js("document.querySelector('.expert-tick input').click(); 0;");
    await p.until('that it is saved', says('#said', 'Saved.'));
    checks.theExpertObjects = sent.at(-1)[2].objects === true && await p.js("document.querySelector('.expert-tick input').checked && !document.querySelector('.expert-tick input').disabled");
    violations.push(...p.violations);
    p.win.destroy();

    p = await visit(`${site.base}/chat`, { prepare });
    await p.until('how many wait', says('#experts-link', 'Questions to experts'));
    Object.assign(items[2], taken);
    p.win.destroy();
    p = await visit(`${site.base}/chat`, { prepare });
    await p.until('how many wait', "document.querySelector('#experts-link b')?.textContent === '1'");
    p.win.destroy();

    // ── Which answer is better? ──
    pairs = ['1', '2'].map((n) => ({ name: 'our-answers-1', item_id: `rev_${n.repeat(26)}`, question: `May we, ${n}? ${EVIL}`, right: `*Yes*, of course. ${EVIL}`, a: `**Certainly** ${EVIL}`, b: `No. ${EVIL}` }));
    p = await visit(`${site.base}/experts`, { prepare });
    await p.until('the tab', "[...document.querySelectorAll('#tabs button')].at(-1)?.textContent === 'Which is better? (2)'");
    await p.js("[...document.querySelectorAll('#tabs button')].at(-1).click(); 0;");
    await p.until('the first pair', says('article', 'May we, 1?'));
    checks.nothingSaysWhoseTheyAre = await p.js("!document.querySelector('main').textContent.includes('our-answers-1') && [...document.querySelectorAll('.expert-answer h3')].map((e) => e.textContent).join() === 'Answer A,Answer B'");
    checks.thePairIsText = await p.js(`document.querySelector('.expert-answer strong').textContent === 'Certainly' && ${harmless}`);
    await p.js("document.querySelector('article details').open = true; 0;");
    await shot(p, 'pair');
    await press(p, 'B is better');
    await p.until('the next one', `${says('article', 'May we, 2?')} && ${says('#said', 'Saved.')}`);
    checks.theJudgementIsSent = JSON.stringify(sent.at(-1)) === JSON.stringify(['POST', `reviews/comparisons/our-answers-1/rev_${'1'.repeat(26)}`, { better: 'b' }]);
    await press(p, 'Both are wrong');
    await p.until('nothing left', says('#page', 'You have nothing to compare now.'));
    violations.push(...p.violations);
    p.win.destroy();

    // ── The administrator ──
    p = await visit(`${site.base}/admin`, { prepare });
    await p.js("document.querySelector('[data-tab=experts]').click(); 0;");
    await p.until('the subject', says('.experts-fields', 'Nobody answers yet'));
    await press(p, 'Experts', "document.querySelector('.experts-fields')");
    await p.until('the search', "document.querySelector('.experts-people input')");
    await p.js("(() => { const i = document.querySelector('.experts-people input'); i.value = 'rit'; i.dispatchEvent(new Event('input')); })(); 0;");
    await p.until('the person', says('.experts-found button', 'rita@example.org'));
    await p.js("document.querySelector('.experts-found button').click(); 0;");
    await p.until('the expert', says('.experts-people li', '1 of 5 at a time'));
    checks.fewRatingsHaveNoShare = await p.js(says('.experts-people li', 'fewer than 5 ratings'));
    checks.theExpertIsAdded = sent.at(-1).slice(0, 2).join(' ') === `PUT review-fields/${FIELD}/reviewers/${RITA}`;
    checks.thePanelIsText = await p.js(harmless);
    await shot(p, 'admin');
    const add = (name) => p.js(`(() => { const f = [...document.querySelectorAll('.experts-form')].at(-1); f.querySelector('input').value = ${JSON.stringify(name)}; f.requestSubmit(); })(); 0;`);
    await add('Taxes');
    await p.until('the new subject', says('.experts-status', 'Taxes is added.'));
    await add('Taxes');
    await p.until('why not', says('.experts-status', 'Not done: there is a subject with this name already'));
    await p.js("[...document.querySelectorAll('.experts-fields > li')].at(-1).querySelectorAll('.experts-buttons button')[2].click(); 0;");
    await p.until('the question', says('.experts-status', 'No more questions about Taxes?'));
    checks.removingAsksFirst = fields.length === 2;
    await press(p, 'Remove it');
    await p.until('that it is gone', says('.experts-status', 'Taxes is removed.'));
    checks.removed = fields.length === 1;
    await p.js("document.querySelector('[data-tab=models]').click(); 0;");
    await p.until('the ratings of the models', says('#tab-models td:nth-child(3)', '75%'));
    checks.theReasonsAreShown = await p.js(says('#tab-models td:nth-child(4)', 'out of date: 2')) && await p.js(harmless);
    await shot(p, 'admin-ratings');
    violations.push(...p.violations);

    checks.pagesFollowThePolicy = violations.length === 0;
    checks.nothingFromElsewhere = elsewhere.length === 0;
    finish(checks, { violations, elsewhere });
});
