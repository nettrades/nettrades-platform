// =============================================================================
// FILE: launcher/test-e2e/mode-switch.js
// PURPOSE:
//   The three operational modes as buttons (launcher/mode-switch.js) in the
//   real Launcher page, under its Content Security Policy, with a stand-in
//   for the main process (mode-switch-stub-preload.js). It checks that:
//     - the Dashboard shows the organisation's mode, with who chose it, when
//       this Launcher administers a Coordinator, and Settings this computer's;
//     - one click asks the main process for the mode, once, and the page then
//       shows the one in force; the one in force can't be pressed again;
//     - "no" in the main process's dialog changes nothing and says nothing;
//     - a failure says why, and a Coordinator that doesn't answer is never
//       shown as a mode;
//     - a mode looser than the organisation's is locked, with the reason;
//     - names from the Coordinator are shown as text.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:mode-switch   (needs a display). test/screens.test.js
//   runs it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, open, finish } = require('./screen');

app.whenReady().then(async () => {
    const { js, until, violations } = await open('mode-switch-stub-preload.js');
    const checks = {};
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const panel = "document.querySelector('.tab-content.active .mode-switch')";
    const button = (mode) => `${panel}.querySelector('[data-mode="${mode}"]')`;
    const pressed = `[...${panel}.querySelectorAll('[aria-pressed="true"]')].map((b) => b.dataset.mode).join()`;
    const status = `${panel}.querySelector('.mode-switch-status').textContent`;
    const show = (tab) => js(`switchTab('${tab}'); 0;`);

    // The administrator of a Coordinator, on the Dashboard.
    await js("window.toggleViewLevel(); 0;");
    await show('dashboard');
    await until('the three buttons', `${panel} && ${panel}.querySelectorAll('.mode-switch-button').length === 3`);
    checks.organisationFirst = await js(`${panel}.querySelector('h3').textContent === 'Operational mode of your organisation' && ${pressed} === 'sovereign'`);
    checks.namesAreTheDocumentedOnes = await js(`[...${panel}.querySelectorAll('.mode-switch-name')].map((n) => n.textContent).join() === '🔴 100% Sovereign AI,🟡 Hybrid Mode,🟢 Cloud'`);
    checks.installationTypeIsNotHere = await js("!document.querySelector('#tab-dashboard .mode-btn')");
    await js(`${button('hybrid')}.click(); 0;`);
    await until('Hybrid Mode in force', `${pressed} === 'hybrid'`);
    await until('what happened', `${status}.startsWith('Switched to 🟡 Hybrid Mode')`);
    checks.askedOnce = same(await js('window.__mode.asked()'), [{ scope: 'organisation', mode: 'hybrid' }]);
    checks.whoChoseIt = await js(`${panel}.querySelector('.mode-switch-detail').textContent.startsWith('Chosen by Ada <b>L.</b> on ')`);
    await js(`${button('hybrid')}.click(); 0;`);
    checks.theOneInForceDoesNothing = (await js('window.__mode.asked()')).length === 1;

    // "No" in the dialog, and a failure.
    await js(`window.__mode.set({ answer: { success: false, cancelled: true } }); ${button('cloud')}.click(); 0;`);
    await until('the buttons again', `!${button('cloud')}.disabled && window.__mode.asked().length === 2 && ${status} === ''`);
    checks.noChangesNothing = await js(`${pressed} === 'hybrid'`);
    await js(`window.__mode.set({ answer: { success: false, error: 'the Coordinator said no <img src=x>' } }); ${button('cloud')}.click(); 0;`);
    await until('why it failed', `${status} === 'Not switched: the Coordinator said no <img src=x>'`);
    checks.failureChangesNothing = await js(`${pressed} === 'hybrid' && ${panel}.querySelector('.mode-switch-status').classList.contains('failed')`);

    // A Coordinator that does not answer.
    await js("window.__mode.set({ organisation: { success: false, scope: 'organisation', error: \"The Coordinator can't be reached (ECONNREFUSED).\" } }); 0;");
    await show('dashboard');
    await until('that it can not be reached', `${panel}.querySelector('.mode-switch-detail').textContent.includes('ECONNREFUSED')`);
    checks.noModeWithoutAnAnswer = await js(`${panel}.querySelectorAll('.mode-switch-button').length === 0`);
    await js("window.__mode.set({ organisation: null, answer: { success: true } }); 0;");
    await js(`${panel}.querySelector('.mode-switch-buttons .btn').click(); 0;`);
    await until("this computer's own mode", `${panel}.querySelector('h3').textContent === 'Operational mode of this computer'`);

    // Anyone, in Settings: this computer, on its own and in an organisation.
    await show('settings');
    await until('the buttons in Settings', `${panel} && ${button('cloud')}`);
    await js(`${button('cloud')}.click(); 0;`);
    await until('Cloud in force', `${pressed} === 'cloud'`);
    checks.askedForThisComputer = same((await js('window.__mode.asked()')).at(-1), { scope: 'computer', mode: 'cloud' });
    await js("window.__mode.set({ policy: { operational_mode: 'hybrid', enrolled: true, api_formats: {}, local: {}, organisation: { operational_mode: 'hybrid', api_formats: {} } } }); 0;");
    await show('settings');
    await until("the organisation's limit", `${button('cloud')} && ${button('cloud')}.disabled`);
    checks.looserIsLocked = await js(`${button('cloud')}.textContent.includes('Set by your organisation') && !${button('sovereign')}.disabled && ${pressed} === 'hybrid'`);

    checks.nothingBecameHtml = await js(`!${panel}.querySelector('b, img')`);
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
