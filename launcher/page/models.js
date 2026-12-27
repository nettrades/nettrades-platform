// =============================================================================
// FILE: launcher/page/models.js
// PURPOSE:
//   The models of this computer: what the screens share about them
//   (models-store.js), the Models screen (models-view.js), and starting a chat
//   with one. For the Advanced view also the models of a Coordinator's own
//   engine, which has a folder of its own.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, state, views, head, action, ask, reason, showToast, switchTab, DownloadSites, ModelsStore, ModelsView, ChatView */
/* exported modelStore, downloadPrefs, forgetDownloadPrefs, chatWith */

// Where models come from first, and whether the other site is tried by itself.
let prefs = null;
async function downloadPrefs() {
    if (!prefs) { const r = await ask('downloadSitesGet'); prefs = DownloadSites.normalisePrefs(r.success ? r : null); }
    return prefs;
}
const forgetDownloadPrefs = () => { prefs = null; };

const modelStore = ModelsStore.createStore({ api: window.api, prefs: downloadPrefs, say: (text, type) => showToast(text, type, 9000) });

/** Opens the chat with a model of this computer, and starts it meanwhile. */
async function chatWith(file) {
    modelStore.seen(file);
    state.chatModelList = null;
    state.selectedModel = `node:${file}`;
    const starting = modelStore.state.loaded === file ? null : modelStore.start(file);
    switchTab('chat');
    const r = await starting;
    if (!r) return;
    if (!r.success) showToast(`The model did not start: ${ModelsView.sentence(r.error)}`, 'error', 12000);
    ChatView.refresh();
}

views.models = () => ModelsView.page(modelStore, { chat: chatWith }, state.viewLevel === 'advanced' ? [engineModels()] : []);

/** The folder of the Coordinator's own engine, where there is one on this computer. */
function engineModels() {
    const section = h('section', { class: 'models-section', 'aria-label': 'Models of the Coordinator on this computer', hidden: '' });
    const draw = async () => {
        const { dockerOnly, entries } = modelStore.state;
        const { canDownload = false, models: list = [] } = await ask('listModels');
        section.hidden = !canDownload && !list.length;
        if (section.hidden) return;
        const choices = [...(entries || []), ...dockerOnly].filter((e) => e.docker);
        const select = h('select', { 'aria-label': 'Model for the Coordinator' }, choices.map((e, i) => h('option', { value: String(i) }, `${e.name} (${ModelsView.sizeText(e.approx_size_bytes)})`)));
        fill(section,
            h('h3', {}, 'Models of the Coordinator on this computer'),
            h('p', { class: 'models-hint' }, 'Its own engine has its own folder with models.'),
            list.length > 0 && h('div', { class: 'rows' }, list.map((m) => h('div', { class: 'row' },
                h('div', { class: 'row-what' }, h('strong', {}, m.name), h('p', {}, `${m.format}, ${ModelsView.sizeText(m.size)}`))))),
            h('div', { class: 'model-actions' },
                canDownload && choices.length > 0 && [select, action('Download for the Coordinator', async () => {
                    const { docker: d } = choices[Number(select.value)];
                    showToast(`${choices[Number(select.value)].name} is being downloaded for the Coordinator`);
                    done(await ask('downloadModel', d), 'It is there now');
                })],
                action('Add a file or folder…', async () => { const r = await ask('uploadModel'); if (!r.canceled) done(r, `Copied to ${r.path}`); })));
    };
    const done = (r, text) => { showToast(r.success ? text : `Not done: ${reason(r)}`, r.success ? 'success' : 'error', 9000); return draw(); };
    const off = modelStore.watch(() => { if (!section.isConnected && section.dataset.shown) off(); });
    queueMicrotask(() => { section.dataset.shown = 'yes'; modelStore.refreshCatalogue().then(draw); });
    return section;
}
