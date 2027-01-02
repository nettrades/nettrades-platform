// =============================================================================
// FILE: launcher/test-e2e/deploy-tab.js
// PURPOSE:
//   Goes through the Deploy tab (#590) as a person does: a new computer,
//   every setup, an installation from the first line to the last, one that
//   fails and one that is cancelled, a computer with a Coordinator and its
//   modules, a new password for the owner, an older version, and Windows without WSL.
//
//     npm run test:deploy        (SHOTS=<folder> also saves pictures)
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, open, finish, wait } = require('./screen');

const CATALOGUE = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'deploy', 'docker', 'catalogue.json'), 'utf8'));
const NEW = 'memory_kb=32000000\ncores=8\ndisk_kb=500000000\ngpu=NVIDIA RTX, 24576 MiB\nhas=git\nhas=python3\nhas=script\nwindow=zenity\n';
const SMALL = NEW.replace('32000000', '6000000').replace(/gpu=.*\n/, '');
const THERE = `${NEW}folder=/home/a/nettrades-platform\nenv=yes\nasks=yes\ncheckout=yes\nversion=v1.4.0\n`;
const overview = (state, change = {}) => `overview=${JSON.stringify({ address: 'ai.example.org', state,
    modules: CATALOGUE.modules.map((m) => ({ ...m, on: m.default, state: m.default ? 'running' : 'off', ...change[m.id] })) })}\n`;
const DONE = `${THERE}phase=0\nphase=1\nphase=2\n`;

app.whenReady().then(async () => {
    const { win, js, until, violations } = await open('deploy-tab-stub-preload.js');
    const checks = {};
    let shots = 0;
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        fs.mkdirSync(process.env.SHOTS, { recursive: true });
        await wait(150);
        shots += 1;
        fs.writeFileSync(path.join(process.env.SHOTS, `deploy-${shots}-${name}.png`), (await win.webContents.capturePage()).toPNG());
    };
    const text = (where = '.deploy-view') => js(`document.querySelector('${where}').innerText`);
    const press = (name, where = '.deploy-view') => js(`{
        const b = [...document.querySelectorAll('${where} button')].filter((x) => (x.getAttribute('aria-label') || x.textContent) === ${JSON.stringify(name)});
        if (b.length !== 1 || b[0].disabled) throw new Error(${JSON.stringify(name)} + ': ' + b.length + ' buttons, or not to be pressed');
        b[0].click(); 0; }`);
    const type = (id, value) => js(`{ const e = document.getElementById('deploy-${id}'); e.value = ${JSON.stringify(value)}; e.dispatchEvent(new Event('input')); 0; }`);
    const computer = async (answer, more = {}) => {
        await js(`window.api.testComputer(${JSON.stringify({ platform: 'linux', answer, ...more })}); switchTab('chat'); switchTab('deploy'); 0;`);
        await until('it has looked', "document.querySelector('.deploy-body').children.length && !document.querySelector('.deploy-status').textContent");
    };
    const command = "document.querySelector('.deploy-plan pre')?.textContent";
    win.setSize(1200, 900);

    // ── A new computer ──────────────────────────────────────────────────────
    await computer(NEW);
    await picture('new');
    const cards = await js("[...document.querySelectorAll('.deploy-card h4')].map((e) => e.firstChild.textContent)");
    checks.everySetupIsThere = JSON.stringify(cards) === JSON.stringify(CATALOGUE.setups.map((s) => s.name));
    checks.plannedCannotBeChosen = await js("document.querySelectorAll('.deploy-planned li').length") === CATALOGUE.planned.length
        && await js("[...document.querySelectorAll('.deploy-planned .btn')].length") === 0;
    const fill = { website: [['address', 'ai.example.org']], worker: [['coordinator', '10.0.0.2'], ['token', `nte2.${'a'.repeat(43)}.${'B'.repeat(600)}`]] };
    checks.everySetupShowsItsCommand = true;
    for (const s of CATALOGUE.setups.filter((x) => x.profile)) {
        await press(`Choose ${s.name}`);
        if (fill[s.id]) await until(`${s.id} says what is missing`, "document.querySelector('.deploy-plan .deploy-refused')");
        for (const [id, value] of fill[s.id] || []) await type(id, value);
        await until(`the command of ${s.id}`, `(${command} || '').includes('nettrades-setup.sh ${s.profile} --auto')`);
        await picture(s.id);
        if (!(await js("document.activeElement.textContent")).length) checks.everySetupShowsItsCommand = false;
        if ((await js(command)).includes('BBBB')) checks.everySetupShowsItsCommand = false;
        await press('Back');
    }

    // Custom: the choice becomes the command, and goes through a file.
    await press('Choose Custom');
    await until('the modules', "document.querySelectorAll('.deploy-tick input').length > 3");
    await js("document.querySelectorAll('.deploy-tick input').forEach((e, i) => { if (e.checked !== (i < 2)) e.click(); }); 0;");
    await until('two modules in the command', `(${command} || '').endsWith('--modules=models,documents')`);
    await press('Save this choice as a file');
    await js("document.querySelectorAll('.deploy-tick input').forEach((e) => { if (e.checked) e.click(); }); 0;");
    await until('none is refused', "/at least one/.test(document.querySelector('.deploy-plan').innerText)");
    await press('Load a choice');
    await until('the saved choice is back', `(${command} || '').endsWith('--modules=models,documents')`);
    checks.aChoiceIsSavedAndLoaded = true;
    await type('address', 'https://x.org/');
    await until('a wrong address is explained', "/Leave out https/.test(document.querySelector('.deploy-plan').innerText)");
    await press('Back');

    // ── Installing ──────────────────────────────────────────────────────────
    await press('Choose Sovereign AI in a Box');
    await until('its command', command);
    await press('Install');
    await until('it has started', 'window.api.testStarted().length === 1');
    await js(`window.api.testSay('\\u001b[32m[INFO]\\u001b[0m hello <b>you</b>\\r\\n Phase 2 — Services\\r\\nPulling\\r\\n'); 0;`);
    await until('the phase and the lines', "document.querySelector('.deploy-phases .now')?.textContent === 'Services' && /Pulling/.test(document.querySelector('.deploy-lines').textContent)");
    checks.linesAreText = await js("document.querySelector('.deploy-lines').children.length") === 0 && (await text('.deploy-lines')).startsWith('[INFO] hello <b>you</b>');
    await picture('installing');
    await js("switchTab('chat'); switchTab('deploy'); 0;");
    await until('it is still shown after another tab', "/Pulling/.test(document.querySelector('.deploy-lines')?.textContent || '')");
    checks.nothingElseMeanwhile = await js("[...document.querySelectorAll('.deploy-body section:not(.deploy-run) .btn')].every((b) => b.disabled)");
    await js(`window.api.testAnswer(${JSON.stringify(DONE + overview('running'))}); window.api.testEnd(0); 0;`);
    await until('it is done', "document.querySelector('.deploy-result')?.textContent === 'Done.' && document.querySelector('.deploy-modules')");
    checks.saysHowToSignIn = (await text('.deploy-run')).includes('first-sign-in');
    await picture('done');
    await press('Close');

    // ── A computer with a Coordinator ───────────────────────────────────────
    await picture('library');
    checks.onlyOneCoordinator = !(await js("[...document.querySelectorAll('.deploy-card h4')].map((e) => e.textContent)")).includes('Sovereign AI Router');
    await press('Open');
    checks.opensItsAddress = (await js('window.api.testOpened().at(-1)')) === 'https://ai.example.org/';
    for (const [name, end] of [['Update', '--upgrade --auto'], ['Check', 'nettrades doctor'], ['Back up', 'nettrades backup'], ['Repair', '--force --auto']]) {
        await press(name, '.deploy-installed');
        await until(`the command for ${name}`, `(${command} || '').endsWith(${JSON.stringify(end)})`);
        await press('Back');
    }
    await press('Add');
    await until('adding the scanner', `(${command} || '').endsWith('modules add scanner')`);
    await press('Add', '.deploy-plan');
    await until('it runs', 'window.api.testStarted().length === 2');
    await js("window.api.testSay('It did not start.\\n'); window.api.testEnd(1); 0;");
    await until('it says that it failed', "/It did not work/.test(document.querySelector('.deploy-result')?.textContent) && document.querySelector('.deploy-modules')");
    await picture('failed');
    await press('Try again');
    await until('the same step again', `(${command} || '').endsWith('modules add scanner')`);
    await press('Add', '.deploy-plan');
    await until('it runs again', 'window.api.testStarted().length === 3');
    await until('that it can be cancelled', "[...document.querySelectorAll('.deploy-run button')].some((b) => b.textContent === 'Cancel' && !b.disabled)");
    await press('Cancel');
    await until('it is cancelled', "/^Cancelled/.test(document.querySelector('.deploy-result')?.textContent)");
    await press('Close');
    checks.failingAndCancelling = true;

    // ── A new password (#905) ───────────────────────────────────────────────
    await computer(DONE + overview('running'));
    await press('New password', '.deploy-installed');
    await until('its step', "document.getElementById('deploy-email')");
    await picture('new-password');
    await js('window.api.testRefuses("There are several owners. Name one of them:\\n  ada@example.org\\n  bob@example.org\\n"); 0;');
    await press('Give a new password');
    await until('why not', "/bob@example.org/.test(document.querySelector('.deploy-step .deploy-refused').textContent)");
    await js("window.api.testRefuses(''); document.querySelector('.deploy-step .deploy-tick input').click(); 0;");
    await type('email', 'ada@example.org');
    await press('Give a new password');
    await until('the password', "document.querySelector('.deploy-secret')");
    checks.aNewPasswordIsShown = (await text('.deploy-secret')).includes('Kd7-first-Pw');
    checks.onlyWhatWasAsked = JSON.stringify(await js('window.api.testAsked()')) === JSON.stringify([['--yes'], ['ada@example.org', '--second-factor', '--yes']]);
    await picture('new-password-shown');
    await press('Close');
    checks.thenItIsGone = !(await js("document.documentElement.innerHTML")).includes('Kd7-first-Pw') && !JSON.stringify(await js('window.api.deployStatus()')).includes('Kd7');

    // ── Other states ────────────────────────────────────────────────────────
    const main = "document.querySelector('.deploy-installed .btn-primary')?.textContent";
    await computer(DONE + overview('stopped', { speech: { state: 'stopped' } }));
    checks.stoppedStarts = await js(main) === 'Start';
    await computer(DONE);
    checks.olderVersionUpdates = await js(main) === 'Update' && (await text()).includes('older version');
    await computer(`${THERE}phase=0\n`);
    checks.unfinishedGoesOn = await js(main) === 'Continue';
    await computer(SMALL);
    await press('Choose Sovereign AI in a Box');
    await until('it says what is little', "document.querySelector('.deploy-fits .tight')");
    checks.tooSmallNeedsAYes = await js("document.querySelector('.deploy-plan .btn-primary').disabled");
    await js("document.querySelector('.deploy-plan .deploy-tick input').click(); 0;");
    checks.thenItGoes = !(await js("document.querySelector('.deploy-plan .btn-primary').disabled"));
    await picture('small');
    await press('Back');
    await press('Choose GPU worker');
    await type('coordinator', '10.0.0.2');
    await type('token', fill.worker[1][1]);
    await until('no graphics card', "document.querySelector('.deploy-fits .no')");
    checks.noCardNoWorker = await js("document.querySelector('.deploy-plan .btn-primary').disabled");
    await press('Back');
    await computer('', { platform: 'win32' });
    checks.windowsNeedsWsl = await js(main) === 'Install WSL' && await js("[...document.querySelectorAll('.deploy-card .btn')].filter((b) => !b.disabled).length") === 1;
    await picture('windows');

    // ── Narrow, and by its rules ────────────────────────────────────────────
    win.setSize(760, 800);
    await computer(DONE + overview('running'));
    checks.nothingIsCutOff = await js("(() => { const v = document.querySelector('.deploy-view'); return v.scrollWidth <= v.clientWidth + 1; })()");
    await picture('narrow');
    checks.everyFieldHasALabel = await js("[...document.querySelectorAll('.deploy-view input, .deploy-view textarea')].every((e) => e.labels.length)");
    checks.contentSecurityPolicy = violations.length === 0;
    finish(checks, { violations });
});
