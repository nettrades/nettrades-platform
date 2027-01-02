// =============================================================================
// FILE: launcher/test-e2e/web-training.js
// PURPOSE:
//   Training a model (#945, training-admin.js) in a real window of the console,
//   from a server without it to a trained model among the others: add training,
//   add examples, train, stop, go on, fail, complete, put it among the models,
//   delete, and remove training again. And the explanations beside the options
//   (explain.js), with the mouse and with the keyboard. The server's visits come
//   when the test says so.
//
//   Run: npm run test:web-training   (needs a display). test/screens.test.js runs
//   it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const server = require('./training-stand-in')(EVIL);
const BASE = '/admin/api/coordinator/training';

function answer({ method, pathname, body, json }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    if (!pathname.startsWith(BASE)) return false;
    return json(...server.answer(method, pathname.slice(BASE.length), body));
}

app.whenReady().then(async () => {
    const site = await webApp({ '/admin': ['admin.html', { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=training`);
    const box = "document.querySelector('.training-admin')";
    const labelled = (text) => `[...${box}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(text)})`;
    const press = (text) => p.js(`${labelled(text)}.click(); 0;`);
    const says = (text) => `${box}?.innerText.includes(${JSON.stringify(text)})`; // what can be seen
    const named = (text) => `${box}.querySelector('#' + [...${box}.querySelectorAll('label')].find((l) => l.textContent === ${JSON.stringify(text)}).htmlFor)`;
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 900))');
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };
    const last = () => JSON.stringify(server.asked.at(-1).slice(1));
    // The server's visit. The page looks every 5 seconds; opening it again looks at once.
    const comes = async (change) => { server.come(change); await p.js("document.querySelector('[data-tab=training]').click(); 0;"); };
    const arrives = (what) => p.until('the order', says(what));

    // Optional: a page that explains, and one button.
    await p.until('the offer', says('Training is optional'));
    checks.saysWhatItNeeds = await p.js(`${says('downloads about 4 GB and keeps 11 GB')} && !${says('1. Examples')}`);
    await picture('training-offer.png');
    await press('Add training');
    await arrives('Training is being added. Asked for by Ada');
    checks.oneOrderAtATime = await p.js(`!${labelled('Add training')}`);
    await comes();
    await p.until('that it is being added', says('You can leave this page.'));
    await comes('installed');
    await p.until('the page', `${says('1. Examples')} && ${says('2. Train')} && ${says('3. Trainings')}`);

    // Examples.
    checks.nothingToStartWithout = await p.js(`${labelled('Start the training')}.disabled`);
    await p.js(`${box}.querySelector('summary').click(); ${box}.querySelector('input[type="text"]').value = 'Help desk'; ${box}.querySelector('textarea').value = 'x'; 0;`);
    // Nothing is sent before it is said who may use what learns from it.
    const sent = server.asked.length;
    await press('Add these');
    const whose = named('Who may use a model that learns from it?');
    checks.asksWhoMayUseIt = server.asked.length === sent && await p.js(`${whose}.value === '' && ${box}.querySelector('input[type="file"]').disabled`);
    await p.js(`${whose}.value = 'wsp_1'; ${whose}.dispatchEvent(new Event('change')); 0;`);
    await picture('training-whose.png');
    await press('Add these');
    await p.until('the file', `${says('Help desk')} && ${says('3 left out as private')}`);
    checks.sendsWhoseItIs = last() === JSON.stringify(['/examples', { name: 'Help desk', text: 'x', workspace_id: 'wsp_1' }]) && await p.js(says('only for Service'));
    checks.saysWhatItLeftOut = await p.js(`${says('240 examples can be used.')} && ${says('Names of people aren\'t found')}`);

    // The answers of the experts: turned off, then nobody allowed it yet, then there are some.
    const again = async () => { await p.js("document.querySelector('[data-tab=training]').click(); 0;"); };
    await p.js(`[...${box}.querySelectorAll('summary')].find((s) => s.textContent === 'From the answers of your experts').click(); 0;`);
    await p.until('that it is off', `${says('This is turned off.')} && !${says('Make examples of them')}`);
    server.experts.on = true;
    await again();
    await p.until('that there are none', `${says('There are none yet.')} && !${says('Make examples of them')}`);
    server.experts.workspaces = [{ workspace_id: 'wsp_1', name: `Service ${EVIL}`, answers: 120 }];
    await again();
    await p.until('the workspaces', `${says('Make examples of them')} && ${says('nobody objects')}`);
    const before = server.asked.length;
    await press('Make examples of them');
    checks.asksWhoMayKnowIt = server.asked.length === before; // the tick is missing
    const agreed = `[...${box}.querySelectorAll('.backups-tick')].find((l) => l.textContent.includes('may know these answers')).querySelector('input')`;
    await p.js(`${agreed}.click(); ${agreed}.scrollIntoView({ block: "center" }); 0;`);
    await picture('training-experts.png');
    await press('Make examples of them');
    await p.until('what came of it', `${says('92 answers can be learned from.')} && ${says('23 questions are kept back to ask the new model.')}`);
    checks.sendsTheWorkspace = last() === JSON.stringify(['/experts', { workspace_id: 'wsp_1', name: 'Answers of our experts', agreed: true }]);
    checks.saysWhoseTheyAre = await p.js(says('92 examples · from your experts · only for Service'));

    // The best model that fits is chosen, and where it trains is said.
    checks.choosesTheModel = await p.js(`${named('Which model learns from them?')}.value === 'middle'`);
    checks.choosesAName = await p.js(`${named('What should it be called?')}.value === 'our-answers-1'`);
    checks.asksBeforeTheModelStops = await p.js(`${says('Automatic: On the graphics card of this server')} && ${says('may stop until the training ends')} && ${labelled('Start the training')}.disabled`);
    const choose = (id) => p.js(`{ const s = ${named('Which model learns from them?')}; s.value = '${id}'; s.dispatchEvent(new Event('change')); } 0;`);
    await choose('huge');
    checks.tooLargeIsSaid = await p.js(`${says('This model needs 48 GB of free graphics memory')} && !${says('may stop until the training ends')}`);
    await choose('tiny');
    checks.smallNeedsNoRoom = await p.js(`!${says('may stop until the training ends')} && !${labelled('Start the training')}.disabled`);
    await choose('middle');

    // An explanation opens under the mouse and with the keyboard. Escape closes it.
    const point = async (selector, x = 5) => {
        await p.js(`${selector}.scrollIntoView({ block: 'center' }); 0;`);
        const at = await p.js(`(() => { const r = ${selector}.getBoundingClientRect(); return [r.x, r.y + r.height / 2]; })()`);
        p.win.webContents.sendInputEvent({ type: 'mouseMove', x: Math.round(at[0] + x), y: Math.round(at[1]) });
    };
    await p.js(`[...${box}.querySelectorAll('summary')].at(-1).click(); 0;`);
    await point(`${named('Examples at the same time')}.parentNode.querySelector('label')`);
    await p.until('the explanation under the mouse', says('which is the fastest'));
    checks.fitsOnThePage = await p.js(`(() => { const r = [...document.querySelectorAll('.explained-text')].find((t) => t.offsetParent).getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; })()`);
    await picture('training-form.png');
    await point(`${box}.querySelector('h3')`);
    await p.until('that it is closed', `!${says('which is the fastest')}`);
    const mark = `${named('How much it can learn in all')}.parentNode.querySelector('button')`;
    await p.js(`${mark}.focus(); 0;`);
    checks.opensWithTheKeyboard = await p.js(says('16 is enough for a tone'));
    await p.js(`${mark}.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); 0;`);
    checks.escapeClosesIt = await p.js(`!${says('16 is enough for a tone')}`);
    checks.everyOptionIsExplained = await p.js(`[...${box}.querySelectorAll('form:has(.explained) :is(input:not([type=checkbox]), select)')].every((i) => document.getElementById(i.getAttribute('aria-describedby'))?.textContent.length > 20)`);

    // Train. Only what was changed is sent.
    await p.js(`${named('How often it reads all examples')}.value = 10; [...${box}.querySelectorAll('.backups-tick')].find((l) => l.textContent.includes('may stop until')).querySelector('input').click(); 0;`);
    await press('Start the training');
    await arrives('A training starts: our-answers-1');
    checks.sendsTheOrder = last() === JSON.stringify(['/orders', { what: 'start', name: 'our-answers-1', model: 'middle', examples: 'trx_0123456789abcdef', epochs: 10, stop_model: true }]);
    await comes();
    await p.until('that it prepares', `${says('and prepares it')} && ${says('is stopped while the training runs')}`);
    checks.onlyOneAtATime = await p.js(`${labelled('Start the training')}.disabled && !${labelled('Remove training from this server')}`);
    await comes({ phase: 'trains', progress: { step: 30, steps: 120, loss: 2, seconds_left: 1500, too_long: 3 } });
    await p.until('how far it is', `${says('Step 30 of at most 120 · about 25 min left')} && ${box}.querySelector('li progress').value === 25`);
    checks.saysWhatWasLeftOut = await p.js(says('3 examples left out'));
    await picture('training-runs.png');
    await press('Stop');
    await arrives('It stops');
    await comes();
    await p.until('that it is stopped', says('⏸️ Stopped: our-answers-1'));
    await press('Go on');
    await arrives('A training goes on: our-answers-1');
    checks.goesOnInTheSameWay = last() === JSON.stringify(['/orders', { what: 'go_on', name: 'our-answers-1', stop_model: true }]);
    await comes({ state: 'failed', phase: null, why: `The memory was too small. ${EVIL}` });
    await p.until('why it failed', says('The memory was too small.'));
    await press('Go on');
    await arrives('A training goes on');
    await comes();
    await p.until('that it runs', says('⏳ our-answers-1'));
    await comes({ state: 'complete', phase: null, bytes: 2.5e9 });
    await p.until('that it is complete', says('✅ our-answers-1'));
    await press('Put it among the models');
    await arrives('It puts this among the models: our-answers-1');
    await comes();
    await p.until('that it is there', says('before people get it'));
    await press('For a data centre');
    await arrives('It makes the folder for a data centre: our-answers-1');
    await comes();
    await p.until('that it is being made', says('⏳ The folder for a data centre is being made'));
    await comes('folder');
    await p.until('where it is', `${says('As a folder for NVIDIA Dynamo')} && !${labelled('For a data centre')}`);
    await picture('training-complete.png');

    // It learned from experts: it is compared before people get it.
    server.now.learned = { 'our-answers-1': 0 };
    Object.assign(server.now.report.trainings[0], { offered: false, folder: false });
    await again();
    await p.until('that it is compared first', `${says('Before people can get it, compare it')} && ${says('only people of their workspace can ask it')} && !${labelled('Put it among the models')}`);
    checks.noStrayNumber = await p.js(`![...${box}.querySelectorAll('li, li *')].some((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.data === '0'))`);
    await press('Compare it with the model in use');
    await arrives('The new model is asked what it has never seen: our-answers-1');
    checks.asksForTheComparison = last() === JSON.stringify(['/orders', { what: 'ask', name: 'our-answers-1' }]);
    await comes();
    await p.until('that the server asks', says('so the model that answers people goes on'));
    server.now.report.work = null;
    const comparison = server.now.comparisons['our-answers-1'];
    Object.assign(comparison, { state: 'experts', in_use: `acme ${EVIL}`, counts: { open: 20, trained: 3, in_use: 1, both: 0, neither: 0 } });
    await again();
    await p.until('how far the experts are', `${says('4 of 24 are judged')} && !${labelled('Compare it with the model in use')}`);
    Object.assign(comparison, { verdict: 'not_better', counts: { open: 0, trained: 12, in_use: 10, both: 2, neither: 0 } });
    await again();
    await p.until('that it is not better', `${says('It isn\'t clearly better')} && !${labelled('Put it among the models')}`);
    Object.assign(comparison, { verdict: 'better', counts: { open: 0, trained: 17, in_use: 4, both: 2, neither: 1 } });
    await again();
    await p.until('that it is better', `${says('Of 24 answers judged by your experts, 17 are better')} && ${labelled('Put it among the models')} !== undefined`);
    await picture('training-compared.png');

    Object.assign(server.now.report.trainings[0], { offered: true }); // and somebody did

    // Somebody takes back an answer that it learned from.
    server.now.learned = { 'our-answers-1': 2 };
    await again();
    await p.until('that it may not be used', says('2 answers that it learned from may not be used any more. Train a new one without them, and delete this one, also among the models.'));

    // Its record, for an audit.
    await press('Record');
    await p.until('the record', says('# Record of the model our-answers-1'));
    await picture('training-record.png');
    await press('Hide the record');
    await p.until('no record', `!${says('# Record of the model')}`);

    // What can't be undone asks first.
    const inTheList = (text) => `[...${box}.querySelectorAll('li')].find((l) => l.textContent.includes('our-answers-1')).querySelectorAll('button')`;
    await p.js(`[...${inTheList()}].find((b) => b.textContent === 'Delete').click(); 0;`);
    checks.deletingAsksFirst = await p.js(`${says('Its examples and its result go with it. The copy among the models stays')} && document.activeElement === ${labelled('Keep it')}`);
    await press('Delete it');
    await arrives('It deletes our-answers-1');
    await comes();
    await p.until('that it is deleted', says('our-answers-1 is deleted.'));
    await press('Remove training from this server');
    checks.removingAsksFirst = await p.js(says('Examples, trainings and models stay, and you can add it again.'));
    await press('Remove it');
    await arrives('Training is being removed');
    await comes();
    await p.until('the offer again', `${says('Training is optional')} && ${labelled('Add training')} !== undefined`);
    checks.isText = await p.js("document.title !== 'owned' && !document.querySelector('.training-admin img')");

    // Who may only look has no buttons.
    Object.assign(server.now, { may_change: false });
    await comes('installed');
    const q = await visit(`${site.base}/admin?tab=training`);
    await q.until('the page', says('3. Trainings'));
    checks.onlyLooking = await q.js(`[...${box}.querySelectorAll('button')].every((b) => b.closest('[hidden]') || b.textContent === 'Record')`);

    checks.pagesFollowThePolicy = p.violations.length + q.violations.length === 0;
    finish(checks, { violations: [...p.violations, ...q.violations] });
});
