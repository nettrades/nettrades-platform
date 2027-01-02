// =============================================================================
// FILE: launcher/test-e2e/web-workflows.js
// PURPOSE:
//   The tab Workflows (#977) in a real window, on the page /workflows that
//   everybody has: build a workflow with the mouse and with the keyboard, drag a
//   step, undo, see what is wrong, save, try, watch the run, publish, and go back
//   to an earlier version. workflows-stand-in.js is the server.
//
//   The mouse is a real one: its presses go through the window, as a person's do.
//   SHOTS=<folder> saves pictures, dark and light.
//
//   Run: npm run test:web-workflows   (needs a display). test/screens.test.js runs
//   it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const server = require('./workflows-stand-in')(EVIL, true);
const BASE = '/ui/workflows';

function answer({ method, url, pathname, body, json, req }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    if (!pathname.startsWith(`${BASE}/`)) return false;
    return json(...server.answer(method, url.slice(BASE.length), body, req.headers['x-nettrades-workspace']));
}

app.whenReady().then(async () => {
    const site = await webApp({ '/workflows': ['workflows.html', { user_name: 'ada' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/workflows`);
    const box = "document.querySelector('.workflows-admin')";
    const labelled = (text, within = box) => `[...${within}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(text)})`;
    const press = (text, within) => p.js(`${labelled(text, within)}.click(); 0;`);
    const says = (text) => `${box}?.innerText.includes(${JSON.stringify(text)})`;
    const named = (text) => `${box}.querySelector('#' + CSS.escape([...${box}.querySelectorAll('.workflow-side label')].find((l) => l.textContent === ${JSON.stringify(text)}).htmlFor))`;
    const type = (text, value) => p.js(`(() => { const e = ${named(text)}; e.value = ${JSON.stringify(value)}; e.dispatchEvent(new Event('input')); e.dispatchEvent(new Event('change')); })(); 0;`);
    const choose = type;
    const titles = () => p.js(`[...${box}.querySelectorAll('.workflow-card strong')].map((s) => s.textContent).join(' | ')`);
    const shows = (list) => `[...${box}.querySelectorAll('.workflow-card strong')].map((s) => s.textContent).join(' | ') === ${JSON.stringify(list)}`;
    const last = () => JSON.stringify(server.asked.at(-1));
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        for (const theme of ['dark', 'light']) {
            // The window is hidden: what changes slowly is ended, and the second picture is the newest one.
            await p.js(`document.documentElement.dataset.theme = '${theme}'; new Promise((r) => setTimeout(r, 200)).then(() => { document.getAnimations().forEach((a) => a.playState === 'running' && a.transitionProperty && a.finish()); })`);
            await p.win.webContents.capturePage();
            await p.js('new Promise((r) => setTimeout(r, 300))');
            fs.writeFileSync(path.join(process.env.SHOTS, `workflows-${name}-${theme}.png`), (await p.win.webContents.capturePage()).toPNG());
        }
        await p.js("document.documentElement.dataset.theme = 'dark'; 0;");
    };
    // What a person does with the mouse: at the middle of an element, or at a point.
    // The picture settles first: on a busy computer it is still being fitted into the window.
    const middle = async (what) => {
        const where = () => p.js(`(() => { const r = ${what}.getBoundingClientRect(); return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }; })()`);
        for (let was = await where(), same = 0; ;) {
            await new Promise((r) => setTimeout(r, 50));
            const now = await where();
            same = now.x === was.x && now.y === was.y ? same + 1 : 0;
            if (same === 3) return now;
            was = now;
        }
    };
    const mouse = (kind, at, more = {}) => p.win.webContents.sendInputEvent({ type: kind, x: at.x, y: at.y, button: 'left', clickCount: 1, ...more });
    const click = async (what) => { const at = await middle(what); mouse('mouseMove', at); mouse('mouseDown', at); mouse('mouseUp', at); };
    const drag = async (from, to) => {
        mouse('mouseMove', from);
        mouse('mouseDown', from);
        for (let n = 1; n <= 6; n += 1) mouse('mouseMove', { x: Math.round(from.x + (to.x - from.x) * n / 6), y: Math.round(from.y + (to.y - from.y) * n / 6) }, { modifiers: ['leftButtonDown'] });
        return () => mouse('mouseUp', to);
    };
    const key = (code, modifiers = []) => { for (const type of ['keyDown', 'keyUp']) p.win.webContents.sendInputEvent({ type, keyCode: code, modifiers }); };
    const card = (id) => `${box}.querySelector('[data-step="${id}"]')`;
    const plus = (n) => `${box}.querySelectorAll('.workflow-add')[${n}]`;

    // ---- The list ------------------------------------------------------------
    await p.until('the list', says('Letters to our leads'));
    checks.saysWhose = await p.js(`${says('Only for you')} && ${says('From Grace')} && ${says('Answer from our documents')}`);
    checks.othersCanBeRun = await p.js(`!!${labelled('Look')}`);
    await picture('list');

    // ---- Building one, with the mouse -----------------------------------------
    await press('New workflow');
    await p.until('the editor', `!!${plus(0)}`);
    checks.nothingToSaveYet = await p.js(`${labelled('Save')}.disabled`);
    await click(plus(0));
    await p.until('the kinds of steps', `${box}.querySelectorAll('.workflow-menu button').length === 5`);
    await picture('kinds');
    await click(`${box}.querySelectorAll('.workflow-menu button')[2]`); // Ask a system
    await p.until('the step', shows('Ask a system'));
    await p.until('what is wrong', `${card('entries')}.classList.contains('wrong') && ${says('Capability is missing')}`);
    await choose('What to ask for', 'crm.leads.search');
    await p.until('the fields of the system', `${says('Stage')} && ${says('Open only')}`);
    await p.until('that it is right', `!${card('entries')}.classList.contains('wrong')`);
    await choose('Stage', 'new');

    // After it, a loop: it takes the list that there is, and its entries can be used inside.
    await click(plus(1));
    await p.js(`[...${box}.querySelectorAll('.workflow-menu button')].find((b) => b.textContent.startsWith('For each')).click(); 0;`);
    await p.until('the loop', shows('Ask a system | For each'));
    checks.takesTheListThatThereIs = await p.js(`${named('The list')}.value === '{{entries}}'`);
    await press('Add inside');
    await p.js(`[...${box}.querySelectorAll('.workflow-menu button')].find((b) => b.textContent.startsWith('Ask a model')).click(); 0;`);
    await p.until('the step inside', shows('Ask a system | For each | Ask a model'));
    await type('What it should do', 'Write to ');
    await p.js(`(() => { const t = ${named('What it should do')}; t.focus(); t.setSelectionRange(9, 9); })(); 0;`);
    await p.js(`[...${box}.querySelectorAll('.workflow-values button')].find((b) => b.textContent === 'This entry: name').click(); 0;`);
    checks.putsInAValue = await p.js(`${named('What it should do')}.value === 'Write to {{item.name}}'`);
    checks.cardSaysItInWords = await p.js(`${card('answer')}.innerText.includes('Write to ‹this entry: name›')`);

    // Dragged out of the loop, to the end. Then back with Ctrl+Z.
    const end = await middle(`[...${box}.querySelectorAll('.workflow-add')].at(-1)`);
    const drop = await drag(await middle(card('answer')), end);
    await p.until('where it would go', `!!${box}.querySelector('.workflow-add.near') && !!document.querySelector('.workflow-ghost')`);
    await picture('drag');
    drop();
    await p.until('the step behind the loop', `WorkflowEditor.unsaved().workflow.steps.length === 3 && !document.querySelector('.workflow-ghost')`);
    // Right after a drag every button works, and the card that was dragged isn't chosen by it.
    await press('Save');
    await p.until('the answer to Save', says('Give the workflow a name first.'));
    await p.js(`${card('answer')}.focus(); 0;`);
    key('z', ['control']);
    await p.until('it back in the loop', 'WorkflowEditor.unsaved().workflow.steps.length === 2');

    // ---- With the keyboard -----------------------------------------------------
    key('c', ['control']);
    key('v', ['control']);
    await p.until('the copy', shows('Ask a system | For each | Ask a model | Ask a model'));
    checks.theCopyHasItsOwnName = await p.js(`!!${card('answer_2')} && document.activeElement === ${card('answer_2')}`);
    key('Delete');
    await p.until('it without the copy', shows('Ask a system | For each | Ask a model'));
    await p.js(`${card('entries')}.focus(); 0;`);
    key('Right');
    await p.until('the next card', `document.activeElement === ${card('each')}`);
    key('Left', ['alt']);
    await p.until('the loop first', shows('For each | Ask a model | Ask a system'));
    key('z', ['control']);
    await p.until('the order from before', shows('Ask a system | For each | Ask a model'));

    // ---- The mouse in the picture -----------------------------------------------
    const zoomed = () => p.js(`${box}.querySelector('.workflow-world').style.transform`);
    const was = await zoomed();
    const empty = await p.js(`(() => { const r = ${box}.querySelector('.workflow-view').getBoundingClientRect(); return { x: Math.round(r.x + 60), y: Math.round(r.bottom - 90) }; })()`);
    (await drag(empty, { x: empty.x + 60, y: empty.y - 30 }))();
    await p.until('the picture moved', `${box}.querySelector('.workflow-world').style.transform !== ${JSON.stringify(was)}`);
    await p.js(`${box}.querySelector('[aria-label="Larger"]').click(); 0;`);
    await p.js(`${box}.querySelector('[aria-label="Show everything"]').click(); 0;`);
    checks.showsEverythingAgain = (await zoomed()) === was;

    // ---- Save, try, publish -----------------------------------------------------
    await press('Save');
    await p.until('the name asked for', says('Give the workflow a name first.'));
    await p.js(`(() => { const n = ${box}.querySelector('.workflow-name'); n.value = 'Offers'; n.dispatchEvent(new Event('input')); })(); 0;`);
    await press('Save');
    await p.until('it saved', `${says('Version 1, published')}`);
    const [method, where, sent, workspace] = server.asked.at(-1);
    checks.savesWhatIsInThePicture = method === 'POST' && where === '/studio/workflows' && sent.name === 'Offers' && sent.shared === 'private'
        && sent.workflow.steps[0].arguments.stage === 'new' && sent.workflow.steps[1].steps[0].instructions === 'Write to {{item.name}}';
    checks.inTheWorkspace = workspace === 'wsp_00000000000000000000000001';
    await p.js(`${card('answer')}.click(); 0;`);
    await type('What it should do', 'Write a short letter to {{item.name}}');
    await p.until('that it is not saved', says('Not saved'));
    await press('Save');
    await p.until('the second version', says('Version 2, not published'));
    await picture('editor');
    await press('Try it');
    await p.until('the run', says('Waits for its turn'));
    checks.triesTheNewOne = last().includes('"version":2');
    server.go(3);
    await p.until('the steps at work', `${card('answer')}.classList.contains('is-running') && ${card('entries')}.classList.contains('is-done') && ${says('1 of 2')}`);
    await picture('running');
    server.go(3);
    await p.until('the end', `${box}.querySelector('.workflows-state').textContent === 'Done'`);
    await p.js(`${card('entries')}.click(); 0;`);
    checks.showsWhatAStepGave = await p.js(`${box}.querySelector('.workflow-side table').innerText.includes('1200')`);
    await picture('done');
    await press('Open the workflow');
    await p.until('the editor again', says('Version 2, not published'));
    await press('Publish');
    await p.until('it published', says('Version 2, published'));
    checks.publishes = last().includes('/publish') && last().includes('{"version":2}');
    await p.js(`${box}.querySelector('.workflow-versions').parentElement.open = true; 0;`);
    await p.until('the versions', says('Version 1'));
    await press('Publish', `${box}.querySelector('.workflow-versions')`);
    await p.until('the earlier one', says('Version 2, not published'));

    // ---- Leaving with changes, and somebody else's -------------------------------
    await p.js(`${card('entries')}.click(); 0;`);
    await type('Name', `Leads ${EVIL}`);
    await press('← All workflows');
    await p.until('the question', says('Your changes aren\'t saved.'));
    await press('Stay here');
    await p.until('the question gone', `!${box}.querySelector('dialog')`);
    checks.asksBeforeItForgets = await p.js(`!!${box}.querySelector('.workflow-view')`);
    // The Launcher makes its panel again: the list offers to go on.
    await p.js(`(() => { const old = ${box}; const made = WorkflowsAdmin.panel({ call: askForWorkflows }); old.replaceWith(made); made.refresh(); })(); 0;`);
    await p.until('the offer to go on', says('has changes that aren’t saved') .replace('’', "'"));
    await press('Go on with it');
    await p.until('the changes', `${card('entries')}.textContent.includes('Leads <img')`);
    await press('← All workflows');
    await p.until('the question', says('Your changes aren\'t saved.'));
    await press('Leave without saving');
    await p.until('the list', says('Your last runs'));
    checks.forgets = await p.js(`!${says('has changes')}`);
    await press('Look');
    await p.until('the one of somebody else', `${box}.querySelector('.workflow-view.locked')`);
    checks.othersAreOnlyLookedAt = await p.js(`!${labelled('Save')} && !${box}.querySelector('.workflow-add') && !!${labelled('Run')}`);
    await press('← All workflows');
    await p.until('the list', says('Your last runs'));

    // ---- An example, and what it asks for -----------------------------------------
    await p.js(`[...${box}.querySelectorAll('button.workflows-card')][0].click(); 0;`);
    await p.until('the example', shows('Look in our documents | Found something? | Write the answer | Say so'));
    await press('Save');
    await p.until('it saved', says('Version 1, published'));
    await picture('example');
    await press('Try it');
    await p.until('the question', "document.querySelector('.workflow-dialog[open]')");
    await picture('asks');
    await p.js("document.querySelector('.workflow-dialog textarea').value = 'What does a chair cost?'; document.querySelector('.workflow-dialog button[type=submit]').click(); 0;");
    await p.until('the run', says('Waits for its turn'));
    checks.sendsTheAnswer = last().includes('{"question":"What does a chair cost?"}');
    await press('Stop');
    await p.until('it stopped', `${box}.querySelector('.workflows-state').textContent === 'Stopped'`);
    await press('Open the workflow');
    await p.until('the settings', `!!${labelled('Delete this workflow')}`);
    await press('Delete this workflow');
    await p.until('the question', says('with all its versions and runs?'));
    await press('Delete it');
    await p.until('the list', says('Your last runs'));
    checks.deletes = server.kept.length === 3;

    // ---- As large as the server allows ----------------------------------------------
    const many = Array.from({ length: 100 }, (_, n) => ({ id: `s${n}`, kind: 'ask', v: 1, title: `Step ${n}`, instructions: 'Hi' }));
    server.add({ name: 'The longest', about: '', workflow: { format: 1, asks: [], steps: many } });
    await p.js("document.querySelector('.workflows-admin').refresh(); 0;");
    await p.until('the longest', says('The longest'));
    const took = await p.js(`(async () => { const from = performance.now(); ${labelled('Change')}.click(); while (${box}.querySelectorAll('.workflow-card').length < 100) await new Promise((r) => setTimeout(r)); ${box}.getBoundingClientRect(); return performance.now() - from; })()`);
    checks.hundredStepsAtOnce = took < 1000;
    // Opened, a long one shows its beginning. Then everything, also after the next change.
    const size = `${box}.querySelector('.workflow-size').textContent`;
    checks.opensReadable = await p.js(size) === '75%';
    await p.js(`${box}.querySelector('[aria-label="Show everything"]').click(); 0;`);
    const change = await p.js(`(() => { const from = performance.now(); ${box}.querySelectorAll('.workflow-card')[50].click(); ${box}.querySelector('.workflow-view').getBoundingClientRect(); return performance.now() - from; })()`);
    checks.aStepIsChosenAtOnce = change < 200;
    checks.showsEverythingWhenAsked = await p.js(size) === '30%';

    checks.textsAreTexts = await p.js("document.title !== 'owned' && !document.querySelector('.workflows-admin img, .workflows-admin script')");
    checks.policy = p.violations.length === 0;
    finish(checks, { took: Math.round(took), change: Math.round(change), violations: p.violations.slice(0, 3), titles: await titles().then((t) => t.slice(0, 60)) });
});
