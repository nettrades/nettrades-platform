// =============================================================================
// FILE: launcher/test-e2e/web-api-docs.js
// PURPOSE:
//   The page /developer (#637) in a real browser window, with the real
//   description of the API (docs/developer/openapi.json). It checks that:
//     - every address is there, with its fields and an example;
//     - the search finds one by its words;
//     - what the description says is shown as text;
//     - nothing is asked of another site, and an answer that says no is said.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:web-api-docs   (needs a display)
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish, ROOT } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const api = JSON.parse(fs.readFileSync(path.join(ROOT, '..', 'docs', 'developer', 'openapi.json'), 'utf8'));
const addresses = Object.values(api.paths).reduce((n, calls) => n + Object.keys(calls).length, 0);
api.paths['/evil'] = { post: { tags: [`x ${EVIL}`], summary: EVIL, description: EVIL, responses: { 200: { description: EVIL } } } };
let refused = false;

app.whenReady().then(async () => {
    const { base } = await webApp({ '/developer': ['api-docs.html', { user_name: `ada ${EVIL}` }] }, ({ pathname, json }) => {
        if (pathname !== '/ui/api-description') return false;
        return refused ? json({ detail: `ask ${EVIL}` }, 403) : json(api);
    });
    const checks = {};
    const elsewhere = [];
    const prepare = (win) => win.webContents.session.webRequest.onBeforeRequest((d, go) => {
        if (!d.url.startsWith(`${base}/`) && !/^(data|blob|devtools):/.test(d.url)) elsewhere.push(d.url);
        go({});
    });
    const harmless = "document.title !== 'owned' && !document.querySelector('main img, main script')";
    const p = await visit(`${base}/developer`, { prepare });
    await p.until('the addresses', "document.querySelector('.api-call')");
    checks.everyAddressIsThere = await p.js("document.querySelectorAll('.api-call').length") === addresses + 1;
    const search = (words) => p.js(`(() => { const s = document.querySelector('.api-search'); s.value = ${JSON.stringify(words)}; s.dispatchEvent(new Event('input')); })(); 0;`);
    const seen = "[...document.querySelectorAll('.api-call:not([hidden])')].filter((e) => e.offsetHeight)";
    await search('PUT /settings/{key}');
    checks.theSearchFindsIt = await p.js(`${seen}.length === 1 && ${seen}[0].textContent.includes('/settings/{key}')`);
    await p.js(`${seen}[0].open = true; 0;`);
    await p.until('its details', `${seen}[0].querySelector('.api-example')`);
    checks.whatItTakes = await p.js(`[...${seen}[0].querySelectorAll('.api-fields code')].map((c) => c.textContent).join().includes('key,value')`);
    checks.theExample = await p.js(`(() => { const t = ${seen}[0].querySelector('.api-example').textContent; return t.startsWith("curl -X PUT '" + location.origin + "/api/settings/{key}'") && t.includes('$NETTRADES_API_KEY') && t.includes('"value"'); })()`);
    // Every one can be opened, whatever its description looks like.
    await search('');
    await p.js("for (const d of document.querySelectorAll('details')) d.open = true; 0;");
    await p.until('all of them', "[...document.querySelectorAll('.api-call')].every((e) => e.querySelector('.api-example'))");
    checks.everythingIsText = await p.js(harmless);
    p.win.setSize(400, 800);
    await p.until('the narrow page', 'innerWidth <= 400');
    checks.fitsAPhone = await p.js('document.documentElement.scrollWidth <= innerWidth');
    if (process.env.SHOTS) {
        p.win.setSize(1280, 900);
        await search('conversations');
        fs.writeFileSync(path.join(process.env.SHOTS, 'api-docs.png'), (await p.win.webContents.capturePage()).toPNG());
    }
    await search('no-such-words');
    checks.nothingFoundIsSaid = await p.js("document.querySelector('[role=status]').textContent.startsWith('Nothing')");
    const violations = [...p.violations];
    p.win.destroy();

    refused = true;
    const no = await visit(`${base}/developer`, { prepare });
    await no.until('why not', "document.querySelector('[role=alert]')?.textContent.startsWith(\"This can't be shown: ask <img\")");
    refused = false;
    await no.js("document.querySelector('#api button').click(); 0;");
    await no.until('the addresses after all', "document.querySelector('.api-call')");
    checks.aRefusalIsText = await no.js(harmless);
    checks.nothingFromAnotherSite = elsewhere.length === 0;
    checks.noViolations = violations.concat(no.violations).length === 0;
    finish(checks, { elsewhere, violations });
});
