// =============================================================================
// FILE: launcher/test-e2e/models-stub-preload.js
// PURPOSE:
//   Preload for the tests of the Models screen (models.js,
//   model-source-screen.js). window.api has every name of the real preload,
//   each an empty success; the names the screen uses answer like the main
//   process, for a computer with a 16 GB graphics card and 64 GB of memory.
//   The catalogue, what suits the computer and the words about the
//   organisation's rule are the real ones.
//
//   The NODE is a stand-in. Nothing happens in it by itself: the test moves
//   a download with __node.move(file, bytes, perSecond) and ends it with
//   __node.end(file, error), so it can look at the page at any point.
//   __node.calls() lists what the page asked for.
//
//   NT_TEST_FILES     the models that are there at the start (file names)
//   NT_TEST_COMPUTER  "small": 8 GB of memory and no graphics card
//   NT_TEST_FIRST     "1": the first-run welcome is shown
//   NT_TEST_OWN       which models may run, as the policy has it (#616);
//   NT_TEST_RULE      where the organisation lets models come from (#310);
//                     "internet" without it
//   NT_TEST_OFFERS    what the Coordinator has (#617), as the NODE says it
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');
const catalog = require('../model-catalog');
const fit = require('../model-fit');
const sites = require('../download-sites');
const modelSource = require('../model-source');
const coordinatorModels = require('../coordinator-models');
const { recommend, hardwareSummary } = require('../first-run');

const GiB = 1024 ** 3;
const small = process.env.NT_TEST_COMPUTER === 'small';
const computer = small
    ? { gpuResult: { gpus: [], errors: {} }, totalRamBytes: 8 * GiB }
    : { gpuResult: { gpus: [{ vendor: 'nvidia', name: 'NVIDIA GeForce RTX 5070 Ti', unified_memory: false, vram_total_mib: 16376, vram_free_mib: 14900 }], errors: {} }, totalRamBytes: 64 * GiB };

const calls = [];
const node = { files: new Map(), loaded: '', jobs: [], freeBytes: Number(process.env.NT_TEST_FREE_GB || 412) * GiB, rule: process.env.NT_TEST_RULE || 'internet', search: true, startError: '' };
const sizes = new Map(catalog.CATALOG.map((e) => [e.filename, e.approx_size_bytes]));
for (const f of JSON.parse(process.env.NT_TEST_FILES || '[]')) node.files.set(f, sizes.get(f) || 2 * GiB);

const yes = (more) => Promise.resolve({ success: true, ...more });
const no = (error, more) => Promise.resolve({ success: false, error, ...more });
const empty = () => yes({ data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;
const answer = (name, f) => { api[name] = (...args) => { calls.push([name, ...JSON.parse(JSON.stringify(args))]); return f(...args); }; };

const jobOf = (file) => node.jobs.find((j) => j.filename === file);
function begin(filename, total, site, entry) {
    if (node.files.has(filename)) return no(`model already exists: ${filename}`);
    const old = jobOf(filename);
    node.jobs = node.jobs.filter((j) => j !== old);
    const job = { id: old ? old.id : String(node.jobs.length + 1).padStart(16, '0'), filename, name: catalog.nameOf(filename), entry, site, resumable: true,
        state: 'running', phase: 'connecting', downloaded_bytes: old ? old.downloaded_bytes : 0, total_bytes: total, bytes_per_second: 0 };
    node.jobs.push(job);
    return yes({ data: { ...job } });
}
const change = (id, f) => { const j = node.jobs.find((x) => x.id === id); if (!j) return no('no such download'); f(j); return yes({ data: { ...j } }); };

answer('nodeDownloads', () => yes({ downloads: node.jobs.map((j) => ({ ...j })), freeBytes: node.freeBytes }));
answer('nodeDownloadPause', (id) => change(id, (j) => { j.state = 'paused'; delete j.phase; j.bytes_per_second = 0; }));
answer('nodeDownloadResume', (id) => change(id, (j) => { j.state = 'running'; j.phase = 'downloading'; delete j.error; }));
answer('nodeDownloadRemove', (id) => { node.jobs = node.jobs.filter((j) => j.id !== id); return yes(); });
answer('nodeModelDelete', (file) => { node.files.delete(file); if (node.loaded === file) node.loaded = ''; return yes({ data: { deleted: file } }); });
// Like internal/modelset: a model with a context of 131,072 tokens of its own.
const settings = new Map();
const settingsOf = (file) => ({ model: file, settings: settings.get(file) || { context_length: null, graphics_card: '', temperature: null }, context: { min: 4096, max: 131072 }, loaded: node.loaded === file });
answer('nodeModelSettings', (file) => (node.settingsError ? no(node.settingsError) : yes({ data: settingsOf(file) })));
answer('nodeModelSettingsSave', (file, chosen) => { if (node.settingsError) return no(node.settingsError); settings.set(file, chosen); return yes({ data: settingsOf(file) }); });
answer('nodeLoadModel', (file) => { if (node.startError) return no(node.startError); node.loaded = file; return yes(); });
answer('nodeUnloadModel', () => { node.loaded = ''; return yes(); });
answer('nodeStatus', () => yes({ data: { paused_until: node.paused || '' }, address: '127.0.0.1:47800' }));
answer('nodePolicySet', (body) => { node.paused = body.paused_until; return yes({ data: {} }); });

const keys = [];
answer('nodeKeysList', () => yes({ data: { keys } }));
answer('nodeKeyCreate', ({ name, scopes, expiresInDays }) => {
    keys.push({ id: String(keys.length + 1).padStart(16, '0'), name, scopes, last4: 'Zx9Q', created: '2026-12-01T09:00:00Z', last_used: null,
        expires_at: expiresInDays ? '2027-03-01T09:00:00Z' : null });
    return yes({ data: { key: `ntk_${'example'.repeat(6)}Zx9Q` } });
});

const entry = (e) => ({ id: e.id, name: e.name, quant: e.quant, version: fit.versionText(e.quant), filename: e.filename, maker: e.maker, about: e.about,
    licence: e.licence, sha256: e.sha256, recommended: e.recommended, approx_size_bytes: e.approx_size_bytes, docker: e.docker,
    sources: e.sources.map((s) => ({ id: s.id, label: s.label })) });
const offers = coordinatorModels.usable({ models: JSON.parse(process.env.NT_TEST_OFFERS || '[]') });
const own = modelSource.ownModels({ success: true, data: { own_models: JSON.parse(process.env.NT_TEST_OWN || 'null') } });
answer('nodeCatalog', () => yes({
    dockerOnly: [], modelSource: node.rule, searchEnabled: node.search,
    modelSourceText: modelSource.describe(node.rule), ownModelsText: own.text,
    recommended: recommend({ catalog: catalog.CATALOG, ...computer }).entry.id,
    entries: coordinatorModels.join(catalog.CATALOG.map(entry), offers, node.rule === 'cache').map((e) => ({ ...e, allowed: own.allows(e.sha256), downloaded: node.files.has(e.filename), suit: fit.suit(catalog.byId(e.id) || fit.asEntry({ filename: e.filename, size_bytes: e.approx_size_bytes }), computer), message: 'Fits: needs ~2.2 GB; 14.1 GB available.' })),
}));
answer('nodeModelAdmission', () => yes({
    loaded: node.loaded,
    models: [...node.files].map(([id, size]) => {
        const e = catalog.byFile(id);
        return { id, name: catalog.nameOf(id), size_bytes: size, badge: 'green', allowed: own.allows((e || {}).sha256), decision: 'allow', message: 'Fits: needs ~2.2 GB; 14.1 GB available.',
            ...(e ? { quant: e.quant, maker: e.maker, licence: e.licence, version: fit.versionText(e.quant) } : {}),
            suit: fit.suit(e || fit.asEntry({ filename: id, size_bytes: size }), computer) };
    }),
}));
answer('nodeCatalogDownload', (id, site) => { const e = coordinatorModels.join(catalog.CATALOG, offers, false).find((x) => x.id === id); return begin(e.filename, e.approx_size_bytes, site, id); });

const FOUND = [
    { id: 'unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF', downloads: 412345, likes: 512, licence: 'apache-2.0' },
    { id: 'someone/Tiny-Coder-GGUF', downloads: 321, likes: 2, licence: null },
];
const VERSIONS = [['Q2_K', 10.5], ['Q4_K_M', 17.3], ['Q8_0', 30.3], ['BF16', 56.9]];
answer('hfSearch', (words) => (words === 'nothing' ? yes({ results: [] }) : yes({ results: FOUND })));
answer('hfFiles', (repo) => {
    if (repo !== FOUND[0].id) return yes({ repo, files: [], best: null });
    const files = VERSIONS.map(([quant, gib]) => {
        const f = { filename: `Qwen3-Coder-30B-A3B-Instruct-${quant}.gguf`, size_bytes: Math.round(gib * GiB), quant };
        return { ...f, name: catalog.nameOf(f.filename), version: fit.versionText(quant), suit: fit.suit(fit.asEntry(f), computer), downloaded: node.files.has(f.filename) };
    });
    return yes({ repo, files, best: fit.best(files).filename });
});
answer('hfDownload', (repo, filename, site) => begin(filename, Math.round(17.3 * GiB), site, null));

answer('firstRunGet', () => {
    const r = recommend({ catalog: catalog.CATALOG, ...computer });
    return yes({ done: process.env.NT_TEST_FIRST !== '1', hardware: hardwareSummary(computer),
        privacy: '🔴 100% Sovereign AI: your questions and files stay on this computer.',
        recommendation: { entry: entry(r.entry), fits: r.fits, reason: r.reason, now: r.now } });
});
api.downloadSitesGet = () => yes({ ...sites.DEFAULTS });
api.isPlatformSetup = () => Promise.resolve(false);
// This computer belongs to no organisation, so the chat has only its own models.
api.coordinatorModels = () => no('This Launcher has no key of a Coordinator');
api.nodePolicyGet = () => yes({ data: { enrolled: false, operational_mode: 'sovereign', api_formats: { chat_completions: true, responses: true, messages: true }, model_source: node.rule, local: {}, unload_after_minutes: 60, temperature_limit: 85, away_after_minutes: 15, stay_awake: true } });
api.onChatText = () => () => {};
contextBridge.exposeInMainWorld('api', api);

contextBridge.exposeInMainWorld('__node', {
    calls: (name) => calls.filter(([n]) => n === name).map(([, ...args]) => args),
    move: (file, bytes, perSecond) => Object.assign(jobOf(file), { downloaded_bytes: bytes, bytes_per_second: perSecond, phase: 'downloading' }),
    phase: (file, phase) => Object.assign(jobOf(file), { phase }),
    end: (file, error) => {
        const j = jobOf(file);
        delete j.phase;
        if (error) Object.assign(j, { state: 'failed', error, bytes_per_second: 0 });
        else { Object.assign(j, { state: 'done', downloaded_bytes: j.total_bytes }); node.files.set(file, j.total_bytes); }
    },
    set: (what) => Object.assign(node, what),
});
