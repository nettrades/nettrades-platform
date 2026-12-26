// =============================================================================
// FILE: launcher/main/model-search.js
// PURPOSE:
//   Searching Hugging Face for models (#308), and which site files come
//   from (#313).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const os = require('os');
const { net } = require('electron');
const vramAdmission = require('../vram-admission');
const modelFit = require('../model-fit');
const hfSearch = require('../hf-search');
const downloadSites = require('../download-sites');
const modelscopeMirror = require('../modelscope-mirror');
const modelCatalog = require('../model-catalog');
const { registerSafe, logInfo, logError } = require('./context');
const { readConfig, changeConfig } = require('./config');
const { startNodeDaemon, nodeCall, nodeErrorMessage, trackNodeDownload } = require('./node');
const { modelSourceGate, modelSearchEnabled, SEARCH_OFF, thisComputer, nodeAdmissionOverride } = require('./node-rules');

// Model search on Hugging Face (#308). hf-search.js makes every request
// (https://huggingface.co only, no redirects, time-out, size limit) through
// Electron's net.fetch, which uses the computer's proxy settings. The page
// sends search words, a repository name and a file name, never a URL or a
// checksum: hf-download takes both from hfSearch.pick, which reads the
// repository's listing here and now. modelSearchEnabled in config.json
// (default on) turns all three off; then nothing is sent to Hugging Face.
const hfFetchJson = hfSearch.makeFetchJson({ fetch: (url, opts) => net.fetch(url, opts) });

const msFetchJson = modelscopeMirror.makeFetchJson({ fetch: (url, opts) => net.fetch(url, opts) });

// Model search reaches Hugging Face, so each of the three handlers below asks
// the organisation's model source first (#310): only 'internet' allows it.
// The daemon refuses downloads itself under cache only; under catalogue
// only, this gate is what keeps search and its downloads off.
registerSafe('hf-search', async (_, query) => {
    if (!modelSearchEnabled()) return SEARCH_OFF;
    const refused = await modelSourceGate('internet');
    if (refused) return refused;
    try {
        return { success: true, results: await hfSearch.search(query, { fetchJson: hfFetchJson }) };
    } catch (e) {
        return { success: false, error: e.message };
    }
});

registerSafe('hf-files', async (_, repo) => {
    if (!modelSearchEnabled()) return SEARCH_OFF;
    const refused = await modelSourceGate('internet');
    if (refused) return refused;
    let listing;
    try {
        listing = await hfSearch.files(repo, { fetchJson: hfFetchJson });
    } catch (e) {
        return { success: false, error: e.message };
    }
    // Fit badges by the VRAM admission rules (#28), as for the catalogue.
    let fit = [];
    try {
        const h = await startNodeDaemon();
        fit = await vramAdmission.evaluateCatalog(h.client,
            listing.files.map((f) => ({ id: f.filename, filename: f.filename, approx_size_bytes: f.size_bytes })),
            { override: nodeAdmissionOverride(), totalRamBytes: os.totalmem(), log: (l) => logInfo(`[node] ${l}`) });
    } catch (e) {
        logInfo(`[hf] fit not checked: ${e.message}`);
    }
    const byName = new Map(fit.map((x) => [x.id, x]));
    const computer = await thisComputer();
    const versions = listing.files.map((f) => {
        const b = byName.get(f.filename) || { badge: 'unknown', downloaded: false, message: '' };
        return { filename: f.filename, name: modelCatalog.nameOf(f.filename), size_bytes: f.size_bytes, quant: f.quant,
            version: modelFit.versionText(f.quant), sha256: f.sha256,
            badge: b.badge, downloaded: !!b.downloaded, message: b.message || '', suit: modelFit.suit(modelFit.asEntry(f), computer) };
    });
    const best = modelFit.best(versions);
    return { success: true, repo: listing.repo, licence: listing.licence, best: best && best.filename, files: versions };
});

// site (#313) is where the file comes from: 'huggingface' (the default, as
// before) or 'modelscope'. The URL and SHA-256 still come from
// hfSearch.pick; for ModelScope, modelscopeMirror.mirrorOf swaps the URL for
// one at ModelScope's commit, and only if ModelScope publishes the same
// file (name, size, SHA-256). ModelScope is asked only here, when the person
// downloads from it, and never with model search off.
registerSafe('hf-download', async (_, repo, filename, site) => {
    if (!modelSearchEnabled()) return SEARCH_OFF;
    const from = site === undefined ? 'huggingface' : site;
    if (!downloadSites.validSite(from)) return { success: false, error: 'unknown download site' };
    const refused = await modelSourceGate('internet');
    if (refused) return refused;
    let f;
    let url;
    try {
        f = await hfSearch.pick(repo, filename, { fetchJson: hfFetchJson });
        url = from === 'modelscope' ? (await modelscopeMirror.mirrorOf(repo, f, { fetchJson: msFetchJson })).url : f.url;
    } catch (e) {
        return { success: false, error: e.message };
    }
    const r = await nodeCall((c) => c.download(url, f.filename, f.sha256, false));
    // Remembered so an automatic update never restarts during the download
    // (ADR-041), through the same helper as every other handler that
    // starts one.
    trackNodeDownload(r);
    if (!r.success && !r.error) r.error = nodeErrorMessage(r);
    if (r.success && r.data && typeof r.data.id === 'string') {
        logInfo(`[node] download ${r.data.id} started: ${f.filename} from ${f.repo} on ${downloadSites.siteLabel(from)} at ${url.split('/resolve/')[1].split('/')[0]} (sha256 pinned)`);
    }
    return r;
});

registerSafe('hf-search-settings-get', async () => ({ success: true, enabled: modelSearchEnabled() }));

registerSafe('hf-search-settings-set', async (_, enabled) => {
    if (typeof enabled !== 'boolean') return { success: false, error: 'enabled must be true or false' };
    try {
        changeConfig({ modelSearchEnabled: enabled });
        logInfo(`Model search on Hugging Face turned ${enabled ? 'on' : 'off'}`);
        return { success: true, enabled };
    } catch (e) {
        logError(`Saving the model search setting failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

// Download sites (#313): the preferred site (downloadSite in config.json)
// and whether a failed download is retried once from the other site
// automatically (downloadAutoFallback, default off). The page decides with
// download-sites.js; these two only store the choice. A config that can't
// be read gives the defaults: Hugging Face first, no automatic retry.
function downloadPrefs() {
    try {
        const cfg = readConfig();
        return downloadSites.normalisePrefs({ preferred: cfg.downloadSite, autoFallback: cfg.downloadAutoFallback });
    } catch (e) {
        logError(`Reading the download site setting failed (defaults used): ${e.message}`);
        return downloadSites.normalisePrefs(null);
    }
}

registerSafe('download-sites-get', async () => ({ success: true, ...downloadPrefs(),
    sites: Object.values(downloadSites.SITES).map((x) => ({ id: x.id, label: downloadSites.siteLabel(x.id) })) }));

registerSafe('download-sites-set', async (_, prefs) => {
    if (!downloadSites.validPrefs(prefs)) return { success: false, error: 'a known site and a true/false retry are needed' };
    try {
        changeConfig({ downloadSite: prefs.preferred, downloadAutoFallback: prefs.autoFallback });
        logInfo(`Download site: ${downloadSites.siteLabel(prefs.preferred)} first; automatic retry from the other site ${prefs.autoFallback ? 'on' : 'off'}`);
        return { success: true, preferred: prefs.preferred, autoFallback: prefs.autoFallback };
    } catch (e) {
        logError(`Saving the download site setting failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});
