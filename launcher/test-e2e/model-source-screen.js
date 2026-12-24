// =============================================================================
// FILE: launcher/test-e2e/model-source-screen.js
// PURPOSE:
//   Loads the real Launcher page (index.html) in Electron, once for each
//   model source the organisation can set (#310), with a stub window.api,
//   opens Models, and checks that:
//     - cache only: the catalogue has no download button, says "Set by your
//       organisation", and the note names the model cache;
//     - catalogue: the catalogue download button is there, with no note;
//     - the Mode panel says where models may come from.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:model-source   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, open, finish } = require('./screen');

async function screen(source) {
    process.env.NT_MODEL_SOURCE = source;
    const { win, js, until } = await open('model-source-stub-preload.js');
    await js(`document.querySelector('.nav-item[data-tab="models"]').click(); 0;`);
    await until('the catalogue', "document.querySelector('#node-catalog-body .catalog-item')");
    await until('where models come from', "(document.getElementById('node-policy-model-source') || {}).textContent");
    const seen = await js(`({
        buttons: document.querySelectorAll('#node-catalog-body .catalog-download').length,
        off: [...document.querySelectorAll('#node-catalog-body .catalog-source-off')].map((x) => x.textContent),
        note: (() => { const n = document.getElementById('node-catalog-source-note'); return n && n.style.display !== 'none' ? n.textContent : ''; })(),
        panel: document.getElementById('node-policy-model-source').textContent,
    })`);
    win.destroy();
    return seen;
}

app.whenReady().then(async () => {
    const cache = await screen('cache');
    const catalogue = await screen('catalogue');
    finish({
        cacheHasNoDownload: cache.buttons === 0 && cache.off.length === 1 && cache.off[0] === 'Set by your organisation',
        cacheIsExplained: /model cache/.test(cache.note) && /model cache/.test(cache.panel),
        catalogueCanDownload: catalogue.buttons === 1 && catalogue.off.length === 0 && catalogue.note === '',
        catalogueIsExplained: /NETTRADES catalogue/.test(catalogue.panel),
    }, { cache, catalogue });
});
