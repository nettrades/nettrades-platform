// =============================================================================
// FILE: launcher/model-source.js
// PURPOSE:
//   Where this NODE may get models (#310, ADR-048 decision 5), from the
//   daemon's GET /v1/policy answer (model_source):
//     internet   Hugging Face search, an address the person types, and the
//                NETTRADES catalogue (a NODE on its own, or an organisation
//                that allows it);
//     catalogue  the NETTRADES catalogue only;
//     cache      the Coordinator's model cache only: nothing from the
//                internet.
//   An enrolled NODE gets the value from its Coordinator. A policy that
//   can't be read, or a value that isn't one of the three, is cache only:
//   the Launcher never allows more than the organisation chose.
//
//   the main process asks allows() before it starts a download (modelSourceGate);
//   the page hides the buttons for downloads that aren't allowed. The daemon
//   refuses every internet download itself under cache only, so the rule
//   holds even for a caller that skips the Launcher.
//
//   index.html loads it as a plain script (ModelSource);
//   the main process and the tests load it through module.exports.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

(function (root) {
    'use strict';

    // Loosest first; the last is the strictest.
    const SOURCES = ['internet', 'catalogue', 'cache'];
    const RANK = { internet: 2, catalogue: 1, cache: 0 };
    const known = (s) => (typeof s === 'string' && Object.prototype.hasOwnProperty.call(RANK, s) ? s : 'cache');

    // The source in force, from the answer of node-policy-get.
    function inForce(r) {
        return known(r && r.success && r.data ? r.data.model_source : undefined);
    }

    // Whether the source in force allows getting a model from want:
    // 'internet' for a search or a typed address, 'catalogue' for a
    // catalogue entry. Under cache only it is neither; what the Coordinator has
    // is always allowed (coordinator-models.js).
    function allows(source, want) {
        const s = known(source);
        return s !== 'cache' && RANK[known(want)] <= RANK[s];
    }

    function describe(source) {
        switch (known(source)) {
        case 'internet': return 'Models may come from Hugging Face search or the NETTRADES catalogue.';
        case 'catalogue': return 'Your organisation allows only models from the NETTRADES catalogue on this computer.';
        default: return 'Your organisation gets models only from its Coordinator\'s model cache. Downloads from the internet are switched off on this computer.';
        }
    }

    // The message for a refused download, or null when it is allowed.
    function refusal(source, want) {
        return allows(source, want) ? null : describe(source);
    }

    /**
     * Which models may run here (#616), from the answer of node-policy-get:
     * allows(sha256), and text, the organisation's rule in words. The NODE
     * enforces it; this only keeps the page from offering what it refuses.
     */
    function ownModels(r) {
        const rule = r && r.success && r.data ? r.data.own_models : null;
        if (!rule || rule.choice === 'any') return { allows: () => true, text: '' };
        const models = Array.isArray(rule.models) ? rule.models : [];
        const names = models.map((m) => m.name).join(', ');
        return {
            allows: (sha256) => models.some((m) => m.sha256 === sha256),
            text: !models.length ? 'Your organisation allows no models on this computer at the moment.'
                : rule.choice === 'fixed' ? `Your organisation uses one model on every computer: ${names}.`
                    : `Your organisation allows these models on this computer: ${names}.`,
        };
    }

    const api = { SOURCES, inForce, allows, describe, refusal, ownModels };
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.ModelSource = api;
})(typeof window !== 'undefined' ? window : globalThis);
