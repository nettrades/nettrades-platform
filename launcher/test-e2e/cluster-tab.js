// =============================================================================
// FILE: launcher/test-e2e/cluster-tab.js
// PURPOSE:
//   The Cluster tab (#480) in the real Launcher page, under its Content
//   Security Policy, with a stand-in for the main process
//   (cluster-tab-stub-preload.js). It checks that:
//     - without a cluster, or without a Coordinator, it says so and offers
//       nothing to start;
//     - a cluster is shown with its model, its computers and its engine, and
//       started by its own id;
//     - while it runs the tab looks again by itself, so "Loading the model"
//       becomes "Ready" without a click, and it stops looking when another
//       tab is open;
//     - before answers are lost it asks, and "no" changes nothing;
//     - a refusal shows the Coordinator's reason;
//     - names from the Coordinator are shown as text.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:cluster   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { ipcMain } = require('electron');
const { app, open, finish } = require('./screen');

const OFF = { state: 'off', why: '', since: null, places: null, context_tokens: null, images: null };
const computer = (name, more) => ({ node_key: `nd-${name}`, name, online: true, gpus: 1, memory_mb: 23552, free_mb: null, in_use: false, ...more });
const cluster = (more) => ({
    success: true,
    data: {
        id: 8, name: 'Lab <b>one</b>', running: false, model_file: 'acme.gguf', model: 'acme-assistant@v3', engine: OFF,
        computers: [computer('Desk <i>1</i>'), computer('desk-2', { online: false })], memory_mb: 23552, layer_assignment: {},
        allow_dynamo_fallback: true, allow_rpc_partial_fallback: false, allow_marketplace_fallback: false, allow_external_api_fallback: false,
        ...more,
    },
});

app.whenReady().then(async () => {
    const { win, js, until, violations } = await open('cluster-tab-stub-preload.js');
    const checks = {};
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    // What the Coordinator answers from now on; done once the page has it.
    const set = (next) => new Promise((done) => {
        ipcMain.once('cluster:has', done);
        win.webContents.send('cluster:set', next);
    });
    const text = (id) => `document.getElementById('${id}').textContent.replace(/\\s+/g, ' ')`;
    const seen = (id) => `document.getElementById('${id}').getClientRects().length > 0`;
    const click = (id) => js(`document.getElementById('${id}').click(); 0;`);
    const toasts = "[...document.querySelectorAll('.toast')].map((t) => t.textContent)";

    // A state is a word of its own beside the name it belongs to.
    const chip = (word) => `[...document.querySelectorAll('#cluster-status .chip')].find((c) => c.textContent === '${word}')`;
    const answer = (words) => js(`[...document.querySelectorAll('.dialog button')].find((b) => b.textContent === '${words}').click(); 0;`);

    // No cluster, and no Coordinator.
    await js("window.toggleViewLevel(); switchTab('cluster'); 0;");
    await until('that there is no cluster', `${text('cluster-status')}.startsWith('No cluster yet')`);
    checks.nothingToStart = !(await js(`${seen('cluster-start')} || ${seen('cluster-stop')} || !!document.getElementById('cluster-computers')`));
    await set({ state: { success: false, error: "The Coordinator can't be reached (ECONNREFUSED)." } });
    await js("document.querySelector('#cluster-refresh').click(); 0;");
    await until('why there is nothing', `${text('cluster-status')}.includes('ECONNREFUSED')`);

    // One that is off.
    await set({ state: cluster({}) });
    await js("document.querySelector('#cluster-refresh').click(); 0;");
    await until('the cluster', `${text('cluster-status')}.includes('Lab <b>one</b>')`);
    checks.itsModelAndState = await js(`${text('cluster-status')}.includes('Lab <b>one</b>Off') && ${text('cluster-status')}.includes('acme-assistant@v3')`);
    checks.itsComputers = await js(`${text('cluster-computers')}.includes('1 of 2 online, 23.0 GB') && ${text('cluster-computers')}.includes('Desk <i>1</i>23.0 GBOnline') && ${text('cluster-computers')}.includes('desk-2')`);
    checks.onlyStart = await js(`${seen('cluster-start')} && !${seen('cluster-stop')} && !!${chip('Off')} && !!${chip('Offline')}`);

    // The Coordinator refuses.
    await set({ answer: { success: false, error: 'acme needs 40.0 GB <img src=x>' } });
    await click('cluster-start');
    await until('the reason', `${toasts}.some((t) => t.includes('Not started: '))`);
    checks.theReason = (await js(toasts)).some((t) => t.includes('Not started: acme needs 40.0 GB <img src=x>'));

    // Started: it loads, and is ready without another click.
    await set({ answer: { success: true }, state: cluster({ running: true, engine: { ...OFF, state: 'starting' } }) });
    await click('cluster-start');
    await until('that it loads', chip('Loading the model'));
    checks.startedByItsId = same(await js('window.__cluster.asked()'), [{ id: 8, on: true }, { id: 8, on: true }]);
    await set({ state: cluster({
        running: true,
        engine: { state: 'ready', why: '', since: 1, places: 4, context_tokens: 262144, images: false },
        computers: [computer('desk-1', { in_use: true }), computer('desk-2')], memory_mb: 47104,
        layer_assignment: { 'nd-1:50052': { hostname: 'desk-1', wg_ip: '10.0.0.5', rpc_port: 50052, start_layer: 0, end_layer: 47, share: 1, memory_mb: 23552 } },
    }) });
    await until('that it is ready, by itself', chip('Ready'));
    checks.whatItCanDo = await js(`${text('cluster-status')}.includes('Answers at once4') && ${text('cluster-status')}.includes((262144).toLocaleString() + ' tokens')`);
    checks.whoWorks = await js(`!!${chip('In use')} && ${text('cluster-computers')}.includes('Joins at the next start')`);
    checks.itsLayers = await js(`${text('layer-assignment-card')}.includes('10.0.0.5:50052') && ${text('layer-assignment-card')}.includes('0 to 47')`);

    // Stopping loses answers: asked first.
    await click('cluster-stop');
    await until('the question', "document.querySelector('.dialog')?.textContent.includes('Answers that are being written now are lost.')");
    checks.cancelHasTheFocus = await js("document.activeElement.textContent === 'Cancel'");
    await answer('Cancel');
    checks.noChangesNothing = (await js('window.__cluster.asked()')).length === 2;
    await set({ state: cluster({}) });
    await click('cluster-stop');
    await until('the question again', "document.querySelector('.dialog')");
    await answer('Stop');
    await until('that it is off', chip('Off'));
    checks.stoppedByItsId = same((await js('window.__cluster.asked()')).at(-1), { id: 8, on: false });

    // Why it waits, and nobody looks while another tab is open.
    await set({ state: cluster({ running: true, engine: { ...OFF, state: 'waiting', why: 'Not there now: <u>desk-2</u>.' } }) });
    await js("document.querySelector('#cluster-refresh').click(); 0;");
    await until('why it waits', `!!${chip('Waiting for its computers')} && ${text('cluster-status')}.includes('Not there now: <u>desk-2</u>.')`);
    checks.nothingBecameHtml = await js("!document.querySelector('#tab-cluster b, #tab-cluster i, #tab-cluster u, #tab-cluster img, .toast img')");
    await js("switchTab('tokens'); 0;");
    const looks = await js('window.__cluster.looks()');
    await new Promise((r) => setTimeout(r, 3500)); // longer than the time between two looks
    checks.looksOnlyWhileOpen = (await js('window.__cluster.looks()')) === looks;

    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
