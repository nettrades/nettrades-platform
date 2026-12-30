// =============================================================================
// FILE: launcher/test-e2e/model-source-screen.js
// PURPOSE:
//   The Models screen in the real Launcher page, once for each model source
//   the organisation can set (#310), with a stand-in for the NODE
//   (models-stub-preload.js). It checks that:
//     - cache only: no model has a download button, also not in its details;
//       each says "Set by your organisation", and the rule names the model
//       cache;
//     - catalogue: our models can be downloaded, the rule names the
//       catalogue, and nothing can be searched on Hugging Face;
//     - internet: both, with no rule to explain.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:model-source   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, open, finish } = require('./screen');
const { CATALOG } = require('../model-catalog');

async function screen(source, offers = []) {
    process.env.NT_TEST_RULE = source;
    process.env.NT_TEST_OFFERS = JSON.stringify(offers);
    const { win, js, until } = await open('models-stub-preload.js');
    await js(`document.querySelector('.nav-item[data-tab="models"]').click(); 0;`);
    await until('the catalogue', "document.querySelector('#node-catalog-body .catalog-item')");
    // Everything that can be opened, and a search with the keyboard.
    await js(`
        for (const b of document.querySelectorAll('#node-catalog-body button[aria-expanded="false"]')) b.click();
        const i = document.getElementById('model-search');
        i.value = 'a'; i.dispatchEvent(new Event('input', { bubbles: true }));
        document.querySelector('.models-search').requestSubmit(); 0;`);
    const seen = await js(`({
        rows: document.querySelectorAll('#node-catalog-body .catalog-item').length,
        buttons: [...document.querySelectorAll('#node-catalog-body button')].filter((b) => b.textContent.startsWith('Download')).length,
        off: [...document.querySelectorAll('#node-catalog-body .catalog-source-off')].map((x) => x.textContent),
        note: (() => { const n = document.getElementById('node-catalog-source-note'); return n.checkVisibility() ? n.textContent : ''; })(),
        search: [...document.querySelectorAll('.models-search button')].some((b) => b.checkVisibility()),
        sent: window.__node.calls('hfSearch').length,
        labels: [...document.querySelectorAll('#node-catalog-body button')].map((b) => b.textContent).filter((t) => t.startsWith('Download from')),
        harmless: !document.querySelector('#node-catalog-body img'),
    })`);
    if (offers.length) {
        await js(`document.querySelector('#node-catalog-body .catalog-item[data-id="coordinator:${offers[1].sha256}"] .btn-primary').click(); 0;`);
        await until('the download', "window.__node.calls('nodeCatalogDownload').length === 1");
        seen.asked = await js("window.__node.calls('nodeCatalogDownload')[0]");
    }
    win.destroy();
    return seen;
}

app.whenReady().then(async () => {
    const cache = await screen('cache');
    const catalogue = await screen('catalogue');
    const internet = await screen('internet');
    // The Coordinator has one model of our catalogue and one of its own (#617).
    const ours = CATALOG[0];
    const offers = [{ sha256: ours.sha256, filename: 'as-they-call-it.gguf', name: 'Ours', size_bytes: ours.approx_size_bytes },
        { sha256: 'c'.repeat(64), filename: 'house-Q4_K_M.gguf', name: 'House model <img src=x>', quant: 'Q4_K_M', licence: 'Own', size_bytes: 2e9 }];
    const shelf = await screen('cache', offers);
    const shelfToo = await screen('internet', offers);
    const from = 'Download from your Coordinator';
    finish({
        cacheHasNoDownload: cache.rows > 3 && cache.buttons === 0 && cache.off.length === cache.rows && cache.off.every((t) => t === 'Set by your organisation'),
        cacheIsExplained: /model cache/.test(cache.note),
        // One button for each row, and one for each of its two sites in the details.
        catalogueCanDownload: catalogue.rows > 3 && catalogue.buttons === 3 * catalogue.rows && catalogue.off.length === 0,
        catalogueIsExplained: /only models from the NETTRADES catalogue/.test(catalogue.note),
        neitherSearches: [cache, catalogue].every((s) => !s.search && s.sent === 0),
        internetHasBoth: internet.buttons === 3 * internet.rows && internet.note === '' && internet.search && internet.sent === 1,
        theCoordinatorsCanBeHad: shelf.rows === cache.rows + 1 && shelf.off.length === cache.rows - 1 && shelf.labels.length === 2 && shelf.labels.every((t) => t === from),
        itIsAskedForItsModel: JSON.stringify(shelf.asked) === JSON.stringify([`coordinator:${offers[1].sha256}`, 'coordinator']),
        itIsOnePlaceMore: shelfToo.labels.length === 2 * internet.rows + 2 && shelfToo.labels.filter((t) => t === from).length === 2 && shelfToo.off.length === 0,
        namesAreText: shelf.harmless && shelfToo.harmless,
    }, { cache, catalogue, internet, shelf, shelfToo });
});
