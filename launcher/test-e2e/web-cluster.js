// =============================================================================
// FILE: launcher/test-e2e/web-cluster.js
// PURPOSE:
//   Making a cluster (#615, cluster-admin.js) in a real window of the console:
//   made with the keyboard and the mouse, changed while it runs, the rule that
//   keeps questions away from it, a refusal, and its end.
//
//   Run: npm run test:web-cluster   (needs a display). test/screens.test.js runs
//   it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');
const { rulesCoordinator, OPEN } = require('./rules-stand-in');

const server = require('./cluster-stand-in')(EVIL);
const rules = rulesCoordinator({ served: ['other-model'] });

function answer({ method, pathname, url, body, json }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    if (pathname === '/admin/api/cluster') return json({ cluster: null });
    if (!pathname.startsWith('/admin/api/coordinator/')) return false;
    const at = url.slice(url.indexOf('/coordinator/') + '/coordinator'.length);
    const sent = body ? JSON.parse(body) : undefined;
    if (at.startsWith('/model-rules')) { const r = rules.answer(method, at, sent); return json(r.data, r.status); }
    return json(...server.answer(method, at, sent));
}

app.whenReady().then(async () => {
    const site = await webApp({ '/admin': ['admin.html', { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=cluster`);
    const box = "document.querySelector('.cluster-admin')";
    const labelled = (text) => `[...${box}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(text)})`;
    const tick = (text) => `[...${box}.querySelectorAll('.backups-tick')].find((l) => l.textContent.startsWith(${JSON.stringify(text)})).querySelector('input')`;
    const press = (what) => p.js(`${what}.click(); 0;`);
    const says = (text) => `${box}?.textContent.includes(${JSON.stringify(text)})`;
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 900))');
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };
    const key = (keyCode) => { for (const type of ['keyDown', ...(keyCode === 'Space' ? ['char'] : []), 'keyUp']) p.win.webContents.sendInputEvent({ type, keyCode }); };
    const since = (n) => JSON.stringify(server.asked.slice(n));

    // The first one: the name with the keyboard, which goes on to the computers.
    await p.until('that there is none', says('Put the graphics cards of several computers together'));
    await press(labelled('Make a cluster'));
    await p.until('the form', `document.activeElement === ${box}.querySelector('input[type=text]')`);
    await p.win.webContents.insertText('office');
    key('Tab');
    await p.until('the first computer', `document.activeElement === ${tick('desk-1')}`);
    key('Space');
    await p.until('that it is chosen', `${tick('desk-1')}.checked`);
    checks.onlyComputersThatLendTheirCard = await p.js(`!${says('studio')} && ${box}.querySelectorAll('input[type=checkbox]').length === 3`);
    checks.saysWhyAFileCannot = await p.js(says('for searching in documents'));
    await press(tick('big-model'));
    await p.until('that it is too little', says('Too little: big-model needs 36.0 GB, and the computer has 16.0 GB.'));
    await press(tick('desk-3'));
    checks.saysWhatIsMissing = await p.js(says('4.0 GB more than you chose'));
    await press(tick('desk-3'));
    await press(tick('desk-2'));
    await p.until('that it fits', says('It fits: big-model needs 36.0 GB, and the computers have together 40.0 GB.'));
    await picture('cluster-form.png');
    await press(labelled('Make the cluster'));
    await p.until('that it is made', says('The cluster is made. Start it above'));
    checks.saysWhatWillAnswer = await p.js(says('Once it is started, big-model answers every question that names no model'));
    checks.made = since(0) === JSON.stringify([['POST', '/rpc-clusters', { name: 'office', model_file: 'big.gguf' }], ['PUT', '/rpc-clusters/8/members', { node_keys: ['w1', 'w2'] }]]);

    // It runs, and a rule keeps the questions away from it.
    server.now.clusters[0].running = true;
    rules.elsewhere('organisation', { ...OPEN, choice: 'fixed', models: ['other-model'], default_model: 'other-model' }, 'Grace');
    await press("document.querySelector('[data-tab=cluster]')");
    await p.until('what the rule does', says('lets only other-model answer'));
    checks.runningOneIsNotRemoved = await p.js(`!${labelled('Remove')}`);
    await picture('cluster-rule.png');
    await press(labelled('Let big-model answer'));
    await p.until('that it is changed', `${says('The rule is changed.')} && !${says('lets only')}`);
    checks.changesTheRule = rules.changesAsked().join() === 'PUT /model-rules/organisation?version=1&even_if_not_served=true' && rules.asked().find((a) => a.method === 'PUT').body.models[0] === 'big-model';

    // Changed while it runs: what is lost is said, and a model that would not fit is not sent.
    await press(labelled('Change'));
    await p.until('what is lost', says('Answers that are being written now are lost'));
    await press(tick('desk-1'));
    checks.keepsAModelThatFits = await p.js(`${labelled('Save and start again')}.disabled`);
    await press(tick('small-model'));
    let before = server.asked.length;
    server.now.refuse = (method) => method === 'PUT';
    await press(labelled('Save and start again'));
    await p.until('why it was refused', says('Not saved: not this time <img'));
    checks.whatWasChosenStays = await p.js(`${tick('small-model')}.checked && !${tick('desk-1')}.checked`);
    server.now.refuse = null;
    before = server.asked.length;
    await press(labelled('Save and start again'));
    await p.until('that it is saved', says('Saved.'));
    checks.losesAComputerLast = since(before) === JSON.stringify([['PUT', '/rpc-clusters/8/members', { node_keys: ['w2'] }]]);
    checks.isText = await p.js("document.title !== 'owned' && !document.querySelector('.cluster-admin img')");

    // It is off, and goes.
    server.now.clusters[0].running = false;
    await press("document.querySelector('[data-tab=cluster]')");
    await p.until('the button', labelled('Remove'));
    await press(labelled('Remove'));
    await p.until('the question', says('Remove the cluster office?'));
    checks.removingAsksFirst = !server.asked.some(([method]) => method === 'DELETE');
    await press(labelled('Remove it'));
    await p.until('that it is gone', says('The cluster is gone.'));

    // Who may only look has no buttons.
    server.now.may_change = false;
    const q = await visit(`${site.base}/admin?tab=cluster`);
    await q.until('the page', says('Put the graphics cards'));
    checks.onlyLooking = await q.js(`${box}.querySelectorAll('button').length === 0`);

    checks.pagesFollowThePolicy = p.violations.length + q.violations.length === 0;
    finish(checks, { violations: [...p.violations, ...q.violations] });
});
