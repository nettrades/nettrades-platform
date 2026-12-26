// =============================================================================
// FILE: launcher/page/welcome.js
// PURPOSE:
//   The welcome at the first start (#302): what this computer is, the model
//   that suits it, and one button that downloads it and starts a chat. The
//   download is one of modelStore's: it goes on when the person hides this,
//   and Downloads shows it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, action, ask, reason, openDialog, closeDialog, switchTab, modelStore, downloadPrefs, chatWith, DownloadSites, ModelsStore, ModelsView */
/* exported offerWelcome */

async function offerWelcome() {
    const r = await ask('firstRunGet');
    if (r.success && r.done === false) showWelcome(r);
}

/** Settings and Home open it again, without an answer from before. */
async function showWelcome(known = null) {
    let open = true;
    const seen = () => { ask('firstRunSet', true); };
    const box = openDialog([h('h2', {}, 'Welcome to NETTRADES'), h('p', { class: 'muted' }, 'Looking at this computer…')],
        { className: 'welcome', label: 'Welcome to NETTRADES', closed: () => { open = false; seen(); } });
    const r = known || await ask('firstRunGet');
    const prefs = await downloadPrefs();
    if (!open) return;

    const go = (id) => { closeDialog(); switchTab(id); };
    const hw = r.hardware || {};
    const rec = r.recommendation;
    const entry = rec && rec.entry;
    const start = [
        h('h2', {}, 'Welcome to NETTRADES'),
        h('p', { class: 'muted' }, 'Your own AI, running on this computer.'),
        h('h3', {}, 'This computer'),
        h('p', {}, `Graphics card: ${hw.gpu || 'unknown'}`), h('p', {}, `Memory: ${hw.ram || 'unknown'}`),
        r.privacy && h('p', {}, r.privacy),
        h('h3', {}, 'Your model'),
    ];
    if (!entry) {
        fill(box, ...start.filter(Boolean), h('p', {}, r.success ? rec.reason : `No model could be recommended: ${reason(r)}`),
            h('div', { class: 'buttons' }, action('Open Models', () => go('models'), 'btn-primary'), action('Close', closeDialog)));
        return;
    }

    const file = entry.filename;
    const site = h('select', { class: 'welcome-source', 'aria-label': 'Download from' },
        DownloadSites.orderSources(entry.sources, prefs.preferred).map((s) => h('option', { value: s.id }, `Download from ${DownloadSites.siteLabel(s.id)}`)));
    const line = ModelsView.track(modelStore, file, entry.name);
    const isHere = () => (modelStore.state.models || []).some((m) => m.id === file);
    let wanted = false; // the person wants to talk to it as soon as it is here
    const talk = () => { closeDialog(); chatWith(file); };
    const get = action('Download and start', () => {
        wanted = true;
        if (isHere()) talk(); else modelStore.download(ModelsStore.itemOf(entry), site.value);
    }, 'btn-primary');
    const other = action('Choose another model', () => go('models'));
    const skip = action('Skip', closeDialog);
    const status = h('p', { class: 'muted welcome-status', role: 'status' });
    fill(box, ...start.filter(Boolean),
        h('p', { class: 'welcome-model' }, `${entry.name}, ${ModelsView.sizeText(entry.approx_size_bytes)} to download`),
        h('p', {}, entry.about || ''), h('p', { class: 'muted' }, `Made by ${ModelsView.modelBy(entry)}. ${rec.reason}`),
        !rec.fits ? h('p', { class: 'warn-text' }, 'This computer may not have enough memory for it.') : rec.now ? h('p', { class: 'warn-text' }, rec.now) : '',
        site, line, h('div', { class: 'buttons' }, get, other, skip), status);
    get.focus();

    function draw() {
        const p = modelStore.progressOf(file);
        const here = isHere();
        const busy = !here && p.is !== 'none' && p.is !== 'done';
        if (here && wanted) { wanted = false; off(); talk(); return; }
        if (busy) wanted = true;
        line.hidden = !busy;
        line.draw(p);
        site.hidden = busy || here;
        get.hidden = other.hidden = busy;
        get.textContent = here ? 'Start chatting' : 'Download and start';
        skip.textContent = busy ? 'Hide' : 'Skip';
        status.textContent = busy ? 'It starts by itself once it is here. When you hide this window, the download goes on: Downloads shows it.'
            : here ? 'It is already on this computer.' : '';
    }
    const off = modelStore.watch(() => { if (box.isConnected) draw(); else off(); });
    draw();
}
