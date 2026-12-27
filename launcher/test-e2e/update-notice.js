// =============================================================================
// FILE: launcher/test-e2e/update-notice.js
// PURPOSE:
//   Loads the real Launcher page (index.html) in Electron with a stub
//   window.api that reports an update downloaded over 24 hours ago (#321,
//   ADR-041), and checks that:
//     - the non-blocking "Restart to finish the update" notice shows;
//     - nothing restarts until "Restart now" is clicked, and that click
//       asks once;
//     - Settings shows that updates are on, the version and the update
//       ready, with a Restart now button and no switch to turn them off.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:update-notice   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, open, finish } = require('./screen');

app.whenReady().then(async () => {
    const { js, until, violations } = await open('update-stub-preload.js');
const notice = "[...document.querySelectorAll('.toast')].find((t) => t.textContent.includes('Restart to finish the update'))";
    const press = (where, words) => js(`[...${where}.querySelectorAll('button')].find((x) => x.textContent === '${words}').click(); 0;`);
    await until('the notice', notice);
    const banner = await js(`({ text: ${notice}.textContent, said: ${notice}.parentElement.getAttribute('role') || ${notice}.parentElement.getAttribute('aria-live') })`);
    const restartsBefore = await js('window.api.testRestarts()');
    await press(notice, 'Restart now');
    await until('the restart', 'window.api.testRestarts() > 0');
    const restartsAfter = await js('window.api.testRestarts()');

    await js("switchTab('updates'); 0;");
    const screen = "document.querySelector('.tab-content.active')";
    await until('the update in Settings', `/ready/.test(${screen}.textContent)`);
    const settings = await js(`${screen}.textContent`);
    const switches = await js(`[...${screen}.querySelectorAll('input[type=checkbox]')].map((e) => [e.id, e.checked])`);
    // Restarting by itself is off until the person asks for it, with the hours.
    const hoursBefore = await js(`${screen}.querySelectorAll('select').length`);
    await js("document.getElementById('night-restart').click(); 0;");
    await until('the hours', `${screen}.querySelectorAll('select').length === 2`);
    await js(`{ const e = ${screen}.querySelector('select'); e.value = '23'; e.dispatchEvent(new Event('change')); } 0;`);
    await until('the new hour', 'window.api.testPlans().length === 2');
    const plans = await js('window.api.testPlans()');
    await js("switchTab('home'); 0;");
    await until('the update on Home', `[...${screen}.querySelectorAll('button')].some((b) => b.textContent === 'Restart now')`);
    await js("switchTab('downloads'); 0;");
    await until('the update in Downloads', `/9\\.9\\.9/.test(${screen}.textContent)`);
    await press(screen, 'Restart now');
    await until('the second restart', 'window.api.testRestarts() === 2');

    finish({
        noticeShown: /Restart to finish the update to NETTRADES v?9\.9\.9/.test(banner.text) && /status|polite/.test(banner.said),
        restartsOnlyWhenAsked: restartsBefore === 0 && restartsAfter === 1,
        settingsSaySo: /NETTRADES v?1\.0\.0/.test(settings) && /Version 9\.9\.9 is ready/.test(settings) && /Only an administrator can turn them off/.test(settings),
        theOnlySwitchIsForTheRestart: JSON.stringify(switches) === '[["night-restart",false]]' && hoursBefore === 0,
        theHoursAreSaved: JSON.stringify(plans) === JSON.stringify([{ restart: true, from: 2, to: 5 }, { restart: true, from: 23, to: 5 }]),
        noCspViolation: violations.length === 0,
    }, { banner, restartsBefore, restartsAfter, settings, switches, plans });
});
