// =============================================================================
// FILE: launcher/test-e2e/gpus-tab.js
// PURPOSE:
//   The GPUs tab in the real Launcher page, under its Content Security
//   Policy, with a stand-in for the main process (gpus-tab-stub-preload.js).
//   It checks that:
//     - this computer's cards are shown, and a computer without one is told
//       that its processor does the work;
//     - the computers that joined the Coordinator are shown with their
//       cards, memory, use and state;
//     - without other computers it says how one joins, and when the
//       Coordinator doesn't answer it says that, not "no computers";
//     - the dashboard counts the same computers;
//     - names from the Coordinator are shown as text.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:gpus   (needs a display). test/screens.test.js runs it
//   on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { ipcMain } = require('electron');
const { app, open, finish } = require('./screen');

const node = (hostname, more) => ({
    node_id: `nod_${hostname}`, hostname, role: 'GPU worker', status: 'online', gpu_count: 2, vram_mb: 49152,
    utilisation: [{ index: 0, percent: 98 }, { index: 1, percent: 12 }], addresses: ['10.0.0.4:50052'],
    last_seen: new Date().toISOString(), ...more,
});

app.whenReady().then(async () => {
    const { win, js, until, violations } = await open('gpus-tab-stub-preload.js');
    const checks = {};
    const set = (next) => new Promise((done) => {
        ipcMain.once('gpus:has', done);
        win.webContents.send('gpus:set', { local: [], nodes: [], errors: [], ...next });
    });
    const text = (id) => `document.getElementById('${id}').textContent.replace(/\\s+/g, ' ')`;
    const refresh = () => js("document.getElementById('btn-gpus-refresh').click(); 0;");

    // Nothing yet: no card here, and nobody has joined.
    await js("window.toggleViewLevel(); switchTab('gpus'); 0;");
    await until('that nobody has joined', `${text('node-gpus-section')}.includes('No other computer has joined yet')`);
    checks.saysHowToJoin = await js(`${text('node-gpus-section')}.includes('Tokens')`);
    checks.processorWorks = await js(`${text('local-gpus-section')}.includes('Models run on its processor')`);

    // Cards here and there.
    await set({
        local: [{ index: 0, vendor: 'nvidia', model: 'RTX <i>5070</i>', memory_mb: 16384, compute_capability: null }],
        nodes: [node('rig <b>one</b>'), node('laptop', { role: 'NODE', status: 'offline', gpu_count: 0, vram_mb: 0, utilisation: [], addresses: [] })],
    });
    await refresh();
    await until('the computers', `${text('node-gpus-section')}.includes('2 computers')`);
    checks.thisComputer = await js(`${text('local-gpus-section')}.includes('GPU 0 — RTX <i>5070</i>') && ${text('local-gpus-section')}.includes('16.0 GB')`);
    const cards = await js("[...document.querySelectorAll('.node-gpu-card')].map((c) => c.textContent.replace(/\\s+/g, ' '))");
    checks.itsCards = ['rig <b>one</b>', 'GPU worker · 10.0.0.4:50052', '● Online', '2 GPUs · 48.0 GB', 'GPU 0: 98% · GPU 1: 12%', 'last seen just now'].every((t) => cards[0].includes(t));
    checks.offlineToo = ['laptop', 'NODE', '● Offline', '0 GPUs'].every((t) => cards[1].includes(t));
    checks.nothingBecameHtml = await js("!document.querySelector('#tab-gpus .card b, #tab-gpus .gpu-name i')");

    // The dashboard counts the same.
    await js("switchTab('dashboard'); 0;");
    await until('the numbers on the dashboard', `${text('demo-status-panel')}.includes('Other computers (2)') && ${text('demo-status-panel')}.includes('2 GPUs · 48 GB')`);

    // No answer isn't "no computers".
    await set({ errors: ["The Coordinator can't be reached (ECONNREFUSED)."] });
    await js("switchTab('gpus'); 0;");
    await until('why there is no list', `${text('local-gpus-section')}.includes('ECONNREFUSED')`);
    checks.noAnswerIsNotNone = !(await js(`${text('node-gpus-section')}.includes('No other computer')`));

    checks.noCspViolation = violations.length === 0;
    finish(checks, { cards, violations });
});
