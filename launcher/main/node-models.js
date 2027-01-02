// =============================================================================
// FILE: launcher/main/node-models.js
// PURPOSE:
//   The models on this computer: downloads, the catalogue, whether a model
//   fits, starting and stopping one.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const os = require('os');
const { dialog } = require('electron');
const vramAdmission = require('../vram-admission');
const modelFit = require('../model-fit');
const firstRun = require('../first-run');
const hfSearch = require('../hf-search');
const downloadSites = require('../download-sites');
const modelCatalog = require('../model-catalog');
const modelSource = require('../model-source');
const coordinatorModels = require('../coordinator-models');
const { getWindow, registerSafe, logInfo, logError } = require('./context');
const { readConfig, changeConfig } = require('./config');
const { daemonRunning, startNodeDaemon, nodeCall, withNodeError, nodeErrorMessage, trackNodeDownload } = require('./node');
const { coordinatorOffers, modelSourceGate, modelSearchEnabled, SEARCH_OFF, thisComputer, freeDisk, nodeAdmissionOverride } = require('./node-rules');

const validDownloadId = (id) => typeof id === 'string' && /^[0-9a-f]{16}$/.test(id);

const BAD_DOWNLOAD_ID = { success: false, error: 'invalid download id' };

// Every download the daemon knows, for the Models screen and the bar at the
// bottom of the window. Each has the name a person knows the model by, the
// site it comes from, and its id in our catalogue, if it is there.
registerSafe('node-downloads', async () => {
    const r = withNodeError(await nodeCall((c) => c.downloads()));
    if (!r.success) return { success: false, error: r.error, downloads: [], freeBytes: -1 };
    const jobs = r.data && Array.isArray(r.data.downloads) ? r.data.downloads : [];
    return { success: true, freeBytes: r.data && Number.isFinite(r.data.free_bytes) ? r.data.free_bytes : -1,
        downloads: jobs.map((j) => ({ ...j, name: modelCatalog.nameOf(j.filename), site: downloadSites.siteOf(j.from),
            entry: (modelCatalog.byFile(j.filename, j.sha256) || { id: null }).id })) };
});

registerSafe('node-download-pause', async (_, id) => {
    if (!validDownloadId(id)) return BAD_DOWNLOAD_ID;
    return withNodeError(await nodeCall((c) => c.downloadPause(id)));
});

// Continuing sends a request to the site again, so the same rules apply as
// for starting: the organisation's model source, and for a model that isn't
// in our catalogue also the switch for the model search.
registerSafe('node-download-resume', async (_, id) => {
    if (!validDownloadId(id)) return BAD_DOWNLOAD_ID;
    const known = withNodeError(await nodeCall((c) => c.downloadStatus(id)));
    if (!known.success) return known;
    // One that comes from the Coordinator only (#617) asks no site.
    if (!known.data.coordinator_only) {
        const ours = !!modelCatalog.byFile(known.data.filename, known.data.sha256);
        if (!ours && !modelSearchEnabled()) return SEARCH_OFF;
        const refused = await modelSourceGate(ours ? 'catalogue' : 'internet');
        if (refused) return refused;
    }
    const r = await nodeCall((c) => c.downloadResume(id));
    trackNodeDownload(r);
    return withNodeError(r);
});

// Takes a download off the list. What has arrived of an unfinished one is deleted.
registerSafe('node-download-remove', async (_, id) => {
    if (!validDownloadId(id)) return BAD_DOWNLOAD_ID;
    return withNodeError(await nodeCall((c) => c.downloadRemove(id)));
});

// Deletes a model from this computer; the daemon stops it first.
registerSafe('node-model-delete', async (_, model) => {
    if (typeof model !== 'string' || !NODE_MODEL_RE.test(model)) return { success: false, error: 'invalid model name' };
    const r = withNodeError(await nodeCall((c) => c.deleteModel(model)));
    if (r.success) logInfo(`[node] deleted the model ${model}`);
    return r;
});

// The settings of one model (#296). The NODE keeps them and checks the values.
registerSafe('node-model-settings', async (_, model) => {
    if (typeof model !== 'string' || !NODE_MODEL_RE.test(model)) return { success: false, error: 'invalid model name' };
    return withNodeError(await nodeCall((c) => c.modelSettings(model)));
});

registerSafe('node-model-settings-save', async (_, model, chosen) => {
    if (typeof model !== 'string' || !NODE_MODEL_RE.test(model)) return { success: false, error: 'invalid model name' };
    const { context_length = null, graphics_card = '', temperature = null } = chosen || {};
    return withNodeError(await nodeCall((c) => c.modelSettingsSave(model, { context_length, graphics_card, temperature })));
});

// VRAM admission (issue #28). See vram-admission.js for the rules. Only a
// measured shortfall refuses; any telemetry failure allows (fail-open).
// The override ("Allow models that may not fit") is an explicit user
// setting, stored in <userData>/config.json, off by default.

// Same rule as the daemon (nettrades-node/internal/engine modelNameRE).
const NODE_MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.[gG][gG][uU][fF]$/;

// The daemon checks memory itself before every load (#102), so "Allow
// models that may not fit" is the daemon's memory_check setting: 'off' when
// the box is ticked, unset (the default, Balanced) when not. A box ticked
// before the daemon had the setting is brought over here, once; an
// organisation that requires the check keeps it (the daemon answers 409).
async function syncOverrideToDaemon(client) {
    if (!nodeAdmissionOverride()) return;
    try {
        const p = await client.policyGet();
        const local = p && p.status === 200 && p.json && p.json.local ? p.json.local.memory_check : undefined;
        if (p && p.status === 200 && local !== 'off') {
            const r = await client.policySet({ memory_check: 'off' });
            if (r.status !== 200) logInfo(`[node] "Allow models that may not fit" not applied: ${nodeErrorMessage(r)}`);
        }
    } catch (e) {
        logInfo(`[node] "Allow models that may not fit" not applied: ${e.message}`);
    }
}

// Returns null to go ahead, or the IPC result that refuses the load.
async function nodeAdmissionGate(model) {
    let r;
    try {
        const h = await startNodeDaemon();
        await syncOverrideToDaemon(h.client);
        r = await vramAdmission.evaluate(h.client, model, {
            override: nodeAdmissionOverride(),
            totalRamBytes: os.totalmem(),
            log: (l) => logInfo(`[node] ${l}`),
        });
    } catch (e) {
        // Fail-open: evaluate() does not throw, but the daemon may not start.
        // The chat itself will then report that error.
        logInfo(`[node] VRAM admission skipped for ${model}: ${e.message}`);
        return null;
    }
    if (r.decision === 'refuse') {
        logInfo(`[node] refused to load ${model}: ${r.message}`);
        return { success: false, status: 409, error: r.message, admission: r };
    }
    return null;
}

// Badges for the Models tab: every downloaded model, green / amber / red.
registerSafe('node-model-admission', async () => {
    try {
        const h = await startNodeDaemon();
        const override = nodeAdmissionOverride();
        const r = await vramAdmission.evaluateAll(h.client, {
            override, totalRamBytes: os.totalmem(), log: (l) => logInfo(`[node] ${l}`),
        });
        const computer = await thisComputer();
        const files = (r.models || []).map((m) => m.id);
        const names = files.map(modelCatalog.nameOf);
        const models = (r.models || []).map((m, i) => {
            const entry = modelCatalog.byFile(m.id);
            const quant = entry ? entry.quant : hfSearch.quantOf(m.id);
            // Two versions of one model: the name says which is which.
            const twice = names.indexOf(names[i]) !== names.lastIndexOf(names[i]);
            // What it needs to look at pictures (#933), as modelStore.download takes it; null: nothing, or nothing is known.
            const part = !m.vision && entry ? entry.pictures : null;
            const pictures = part ? { entry: part.id, filename: part.filename, name: part.name, repo: null, size: part.approx_size_bytes, sites: part.sources.map((s) => s.id) } : null;
            return { ...m, pictures, name: twice ? `${names[i]} (${quant || m.id})` : names[i], quant, version: modelFit.versionText(quant),
                maker: entry ? entry.maker : null, licence: entry ? entry.licence : null, about: entry ? entry.about : null,
                suit: modelFit.suit(entry ? { ...entry, approx_size_bytes: m.size_bytes } : modelFit.asEntry({ filename: m.id, size_bytes: m.size_bytes }), computer) };
        });
        // Where a new chat begins (new-chat.js). A card that can't be read isn't none.
        const processorOnly = !computer.gpuError && !!computer.gpuResult && vramAdmission.memoryBudget(computer.gpuResult).kind === 'cpu';
        return { success: r.ok, error: r.error, models, budget: r.budget, gpuError: r.gpuError, loaded: r.loaded, override, processorOnly, newChatsHere: processorOnly && staysHere() };
    } catch (e) {
        return { success: false, error: e.message, models: [] };
    }
});

// On a computer without a graphics card the person chose a model here (true) or
// one of the organisation (false).
registerSafe('new-chats-here', (_, here) => { changeConfig({ newChatsHere: here === true }); return { success: true }; });
function staysHere() {
    try { return readConfig().newChatsHere === true; } catch (_) { return true; } // unknown: nothing goes elsewhere by itself
}

// "Start" on a model card: check, then load it with a 1-token chat (the
// daemon loads a model on the first chat that names it).
registerSafe('node-load-model', async (_, model) => {
    if (typeof model !== 'string' || !NODE_MODEL_RE.test(model)) return { success: false, error: 'invalid model name' };
    const refused = await nodeAdmissionGate(model);
    if (refused) return refused;
    const r = await nodeCall((c) => c.chat({ model, messages: [{ role: 'user', content: 'Hi' }], max_tokens: 1 }));
    // Show the daemon's reason (e.g. "llama-server did not become ready")
    // rather than a bare failure. The daemon answers {"error":{"message","code"}}.
    if (!r.success && !r.error) r.error = nodeErrorMessage(r);
    return r;
});

// Stop the loaded model (Launcher retest A4). With no daemon running there is
// nothing loaded: answer without starting one just to unload.
registerSafe('node-unload-model', async () => {
    if (!daemonRunning()) return { success: true, data: { unloaded: null } };
    const r = await nodeCall((c) => c.unloadModel());
    if (!r.success && !r.error) r.error = nodeErrorMessage(r);
    return r;
});

// A model that the Coordinator offers now, under the file name that our
// catalogue has for it, so it is the same model afterwards.
async function fromCoordinator(id) {
    const { offers, error } = await coordinatorOffers();
    const ours = typeof id === 'string' ? modelCatalog.byId(id) : null;
    const offer = coordinatorModels.offerOf(offers, id, ours);
    if (!offer) return { success: false, error: error || 'Your Coordinator doesn\'t have this model any more.' };
    const r = await nodeCall((c) => c.coordinatorDownload(ours ? ours.filename : offer.filename, offer.sha256));
    trackNodeDownload(r);
    if (r.success) logInfo(`[node] download ${r.data && r.data.id} started: ${offer.filename} from the Coordinator`);
    return withNodeError(r);
}

// Model catalogue → Node download. The renderer sends only a catalogue id;
// the URL, file name and SHA-256 come from model-catalog.js. The daemon does
// the download (https only, no private targets, .part + rename, SHA-256
// check). Without a pinned SHA-256 the user must confirm in a native dialog
// (the renderer cannot set allow_unverified on its own).

registerSafe('node-catalog', async () => {
    const base = modelCatalog.CATALOG.map((e) => ({ id: e.id, name: e.name, quant: e.quant, version: modelFit.versionText(e.quant),
        filename: e.filename, recommended: e.recommended,
        maker: e.maker, about: e.about, licence: e.licence, sha256: e.sha256,
        verified: !!e.sha256, approx_size_bytes: e.approx_size_bytes, docker: e.docker,
        sources: e.sources.map((s) => ({ id: s.id, label: s.label })) }));
    const dockerOnly = modelCatalog.DOCKER_ONLY.map((e) => ({ id: e.id, name: e.name, approx_size_bytes: e.approx_size_bytes, docker: e.docker }));
    try {
        const h = await startNodeDaemon();
        const evals = await vramAdmission.evaluateCatalog(h.client, modelCatalog.CATALOG, {
            override: nodeAdmissionOverride(), totalRamBytes: os.totalmem(), log: (l) => logInfo(`[node] ${l}`),
        });
        const byId = new Map(evals.map((x) => [x.id, x]));
        // The source in force, so the page shows only the downloads it allows (#310).
        const policy = await nodeCall((c) => c.policyGet());
        const source = modelSource.inForce(policy);
        const own = modelSource.ownModels(policy);
        const computer = await thisComputer();
        const { offers, error: coordinatorError } = await coordinatorOffers();
        const cacheOnly = source === 'cache';
        const entries = coordinatorModels.join(base, offers, cacheOnly);
        const available = new Set(entries.filter((e) => own.allows(e.sha256) && (!cacheOnly || e.atCoordinator)).map((e) => e.id));
        const best = firstRun.recommend({ catalog: modelCatalog.CATALOG.filter((e) => available.has(e.id)), ...computer, freeDiskBytes: await freeDisk() });
        return { success: true, dockerOnly, searchEnabled: modelSearchEnabled(),
            entries: entries.map((e) => ({ ...e, ...byId.get(e.id), allowed: own.allows(e.sha256),
                suit: modelFit.suit(modelCatalog.byId(e.id) || modelFit.asEntry({ filename: e.filename, size_bytes: e.approx_size_bytes }), computer) })),
            coordinatorError,
            recommended: best.entry && best.fits ? best.entry.id : null,
            modelSource: source, modelSourceText: modelSource.describe(source), ownModelsText: own.text };
    } catch (e) {
        // No daemon: still show the catalogue, unchecked.
        return { success: true, nodeError: e.message, recommended: null, searchEnabled: modelSearchEnabled(),
            entries: base.map((x) => ({ ...x, badge: 'unknown', downloaded: false, suit: modelFit.suit(null, { gpuError: e.message }),
                message: `The Node is not running (${e.message}).` })), dockerOnly };
    }
});

registerSafe('node-catalog-download', async (_, id, sourceId) => {
    if (sourceId === downloadSites.COORDINATOR) return fromCoordinator(id);
    const entry = typeof id === 'string' ? modelCatalog.byId(id) : null;
    if (!entry) return { success: false, error: 'unknown catalogue model' };
    const source = modelCatalog.sourceOf(id, sourceId);
    if (!source) return { success: false, error: 'unknown download source' };
    const refused = await modelSourceGate('catalogue');
    if (refused) return refused;
    let allowUnverified = false;
    if (!entry.sha256) {
        const choice = await dialog.showMessageBox(getWindow() || undefined, {
            type: 'warning',
            buttons: ['Cancel', 'Download anyway'],
            defaultId: 0,
            cancelId: 0,
            title: 'Unverified download',
            message: `${entry.name} has no pinned checksum.`,
            detail: `The file cannot be checked against a known SHA-256 after it downloads, so a corrupted or altered file would not be detected.\n\nSource: ${source.label} (${source.url})`,
        });
        if (choice.response !== 1) return { success: false, cancelled: true, error: 'Download cancelled' };
        allowUnverified = true;
        logInfo(`[node] user confirmed an unverified download of ${entry.filename}`);
    }
    const r = await nodeCall((c) => c.download(source.url, entry.filename, entry.sha256 || '', allowUnverified));
    // Remembered so an automatic update never restarts during the download
    // (the catalogue and the first-run welcome both start downloads here).
    trackNodeDownload(r);
    if (!r.success && !r.error) r.error = nodeErrorMessage(r);
    if (r.success) logInfo(`[node] download ${r.data && r.data.id} started: ${entry.filename} from ${source.label} (${source.url})`);
    return r;
});

registerSafe('node-admission-settings-get', async () => ({ success: true, allowOversizedModels: nodeAdmissionOverride() }));

registerSafe('node-admission-settings-set', async (_, settings) => {
    if (!settings || typeof settings.allowOversizedModels !== 'boolean') {
        return { success: false, error: 'allowOversizedModels must be true or false' };
    }
    // The daemon enforces the check, so the setting goes there first: an
    // organisation that requires the check refuses it (409), and then the
    // box stays as it was.
    try {
        const h = await startNodeDaemon();
        const r = await h.client.policySet({ memory_check: settings.allowOversizedModels ? 'off' : null });
        if (r.status === 409) {
            return { success: false, error: `Your organisation requires the memory check: ${nodeErrorMessage(r)}` };
        }
        if (r.status !== 200) return { success: false, error: nodeErrorMessage(r) };
    } catch (e) {
        return { success: false, error: `The NODE is not running, so the setting was not changed (${e.message}).` };
    }
    try {
        changeConfig({ nodeAllowOversizedModels: settings.allowOversizedModels });
        logInfo(`Model-size override ("Allow models that may not fit") set to ${settings.allowOversizedModels}`);
        return { success: true, allowOversizedModels: settings.allowOversizedModels };
    } catch (e) {
        logError(`Saving the model-size override failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

module.exports = { nodeAdmissionGate };
