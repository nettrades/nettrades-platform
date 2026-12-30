// =============================================================================
// FILE: launcher/download-sites.js
// PURPOSE:
//   The sites a model can be downloaded from, and what happens after a
//   failed download (#313, part of #296). Loaded by the main process (require) and
//   by the page (index.html, as window.DownloadSites).
//
//   SITES             Hugging Face and ModelScope, each with the country of
//                     the company that runs it; the page names a site with
//                     siteLabel(), e.g. "ModelScope (China)", so a person
//                     knows where a request goes before sending it.
//   siteOf            the site a host name belongs to: the NODE says where
//                     each download comes from.
//   DEFAULTS          Hugging Face first, no automatic retry.
//   normalisePrefs    the stored preferences, read safely: an unknown site
//                     is Hugging Face; the retry is on only if exactly true.
//   validPrefs        what download-sites-set accepts from the page.
//   COORDINATOR       the organisation's own Coordinator, which comes before
//                     any site when it has the model (coordinator-models.js).
//   orderSources      a copy of an entry's sources with the preferred site
//                     first, after the Coordinator.
//   afterFailure      after a failed download, given the sites already
//                     tried in this attempt:
//                       auto   start the next site now. Only when the
//                              person turned the retry on, and only once:
//                              one site has been tried;
//                       offer  show a button for the next site; nothing is
//                              sent to it unless the person clicks;
//                       none   every site has been tried.
//
//   Every site serves the same file under the same pinned SHA-256: the
//   catalogue pins one value per model (model-catalog.js), and model
//   search takes it from the Hugging Face listing (hf-search.js). The NODE
//   refuses a file that does not match, whichever site it came from.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    const SITES = Object.freeze({
        huggingface: Object.freeze({ id: 'huggingface', label: 'Hugging Face', country: 'United States', host: 'huggingface.co' }),
        modelscope: Object.freeze({ id: 'modelscope', label: 'ModelScope', country: 'China', host: 'www.modelscope.cn' }),
    });
    const DEFAULTS = Object.freeze({ preferred: 'huggingface', autoFallback: false });

    // Not a site: where a computer of an organisation asks first (#617).
    const COORDINATOR = 'coordinator';

    const has = (id) => typeof id === 'string' && Object.prototype.hasOwnProperty.call(SITES, id);

    function validSite(id) {
        return has(id);
    }

    function siteLabel(id) {
        if (id === COORDINATOR) return 'your Coordinator';
        return has(id) ? `${SITES[id].label} (${SITES[id].country})` : String(id);
    }

    /** The site a host name belongs to, or null. */
    function siteOf(host) {
        if (host === COORDINATOR) return COORDINATOR; // so the NODE names it
        const site = Object.values(SITES).find((s) => s.host === host);
        return site ? site.id : null;
    }

    function normalisePrefs(raw) {
        const p = raw && typeof raw === 'object' ? raw : {};
        return { preferred: has(p.preferred) ? p.preferred : DEFAULTS.preferred, autoFallback: p.autoFallback === true };
    }

    function validPrefs(p) {
        return !!p && typeof p === 'object' && has(p.preferred) && typeof p.autoFallback === 'boolean';
    }

    function orderSources(sources, preferred) {
        const list = Array.isArray(sources) ? sources.slice() : [];
        const i = list.findIndex((s) => s && s.id === preferred);
        const first = list[0] && list[0].id === COORDINATOR ? 1 : 0; // it stays the first
        if (i > first) list.splice(first, 0, ...list.splice(i, 1));
        return list;
    }

    function afterFailure({ sources, tried, prefs }) {
        const done = Array.isArray(tried) ? tried : [];
        const next = (Array.isArray(sources) ? sources : []).find((s) => s && !done.includes(s.id)) || null;
        if (!next) return { action: 'none', source: null };
        const auto = normalisePrefs(prefs).autoFallback && done.length === 1;
        return { action: auto ? 'auto' : 'offer', source: next };
    }

    const api = { SITES, COORDINATOR, DEFAULTS, validSite, siteLabel, siteOf, normalisePrefs, validPrefs, orderSources, afterFailure };
    root.DownloadSites = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
