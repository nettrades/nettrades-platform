// =============================================================================
// FILE: launcher/test-e2e/major-version.js
// PURPOSE:
//   A new major version beside an automatic patch (#629), on the real page
//   with a stub window.api (update-stub-preload.js): it is shown on Home,
//   Downloads and Updates while the patch downloads, and nothing is fetched
//   before "Get version 2.0.0" is pressed.
//   Run: npm run test:major-version
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
process.env.NT_MAJOR = 'yes';
const { app, open, finish } = require('./screen');

app.whenReady().then(async () => {
    const { js, until, violations } = await open('update-stub-preload.js');
    const toasts = "[...document.querySelectorAll('.toast')].filter((t) => t.textContent.includes('new major version'))";
    const screen = "document.querySelector('.tab-content.active')";
    const press = (where, words) => js(`[...${where}.querySelectorAll('button')].find((x) => x.textContent === '${words}').click(); 0;`);
    const has = (words) => `[...${screen}.querySelectorAll('button')].some((b) => b.textContent === '${words}')`;

    await js("switchTab('home'); 0;");
    await until('it on Home', has('Look at it'));
    await js('window.api.testTell(false); 0;');
    const quiet = await js(`${toasts}.length`);
    await js('window.api.testTell(true); 0;');
    await until('the message', `${toasts}.length === 1`);
    await js("switchTab('downloads'); 0;");
    await until('it in Downloads', has('Get version 2.0.0'));
    const besidePatch = await js(`${screen}.textContent.includes('Version 1.5.0 is being downloaded') && ${screen}.textContent.includes('NETTRADES Launcher v2.0.0')`);
    await press(`${toasts}[0]`, 'Look at it');
    await until('it under Updates', `state.currentView === 'updates' && ${has('Get version 2.0.0')}`);
    const said = await js(`${screen}.textContent`);
    const before = await js('window.api.testWanted().length');
    await press(screen, 'Get version 2.0.0');
    await until('the download', `/being downloaded: 12%/.test(${screen}.textContent)`);
    const wanted = await js('window.api.testWanted()');

    finish({
        toldOnce: quiet === 0,
        saysWhatItMeans: /something can work differently. It comes only when you say so/.test(said),
        majorBesidePatch: besidePatch,
        nothingBeforeTheirWord: before === 0 && JSON.stringify(wanted) === '["2.0.0"]',
        noCspViolation: violations.length === 0,
    }, { quiet, said, wanted });
});
