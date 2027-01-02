// =============================================================================
// FILE: launcher/main/node-rules.js
// PURPOSE:
//   What decides about the models of this computer: the organisation's rule for
//   where they may come from, the switch for the search, the memory, and
//   whether a model that is too large may start.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const os = require('os');
const modelFit = require('../model-fit');
const modelSource = require('../model-source');
const coordinatorModels = require('../coordinator-models');
const { logInfo, logError } = require('./context');
const { readConfig } = require('./config');
const { nodeCall, withNodeError } = require('./node');

// Where this NODE may get models (#310): the daemon's policy, read for each
// download, so a change from the Coordinator applies to the next one. A
// refused download answers with the organisation's rule (model-source.js);
// an unreadable policy is cache only, so nothing downloads.
async function modelSourceGate(want) {
    const source = modelSource.inForce(await nodeCall((c) => c.policyGet()));
    const refused = modelSource.refusal(source, want);
    if (!refused) return null;
    logInfo(`[node] download refused by the model source in force (${source})`);
    return { success: false, setByOrganisation: true, modelSource: source, error: refused };
}

// The search on Hugging Face (#308) can be turned off in Settings.
function modelSearchEnabled() {
    try {
        return readConfig().modelSearchEnabled !== false;
    } catch (e) {
        logError(`Reading the model search setting failed (search off): ${e.message}`);
        return false;
    }
}

const SEARCH_OFF = { success: false, off: true, error: 'Model search is turned off in Settings.' };

// What this computer has, for "Runs well on this computer" (model-fit.js).
// It doesn't change while it runs, so an answer is kept for a minute; one
// that could not be read is asked for again.
let computerKnown = { at: 0, value: null };

async function thisComputer() {
    if (computerKnown.value && Date.now() - computerKnown.at < 60_000) return computerKnown.value;
    const [r, health] = [withNodeError(await nodeCall((c) => c.gpus())), await nodeCall((c) => c.health())];
    // A card that the engine can't use (#934) counts for nothing: a model that was
    // chosen for it would be far too slow on the processor.
    const unused = health.success && !!(health.data && health.data.card_not_used);
    const value = { gpuResult: r.success ? { ...r.data, ...(unused && { gpus: [], unused }) } : null, gpuError: r.success ? '' : r.error, totalRamBytes: os.totalmem() };
    if (modelFit.unreadable(value.gpuResult, value.gpuError) === null) computerKnown = { at: Date.now(), value };
    return value;
}

// The room on the drive for models, or -1 when the NODE can't say.
async function freeDisk() {
    const r = withNodeError(await nodeCall((c) => c.downloads()));
    return r.success && r.data && Number.isFinite(r.data.free_bytes) ? r.data.free_bytes : -1;
}

// VRAM admission (vram-admission.js): "Start models that may be too large" is
// a setting of the person, stored in config.json and off by default.
function nodeAdmissionOverride() {
    try {
        return readConfig().nodeAllowOversizedModels === true;
    } catch (e) {
        logError(`Reading the model-size override failed (treated as off): ${e.message}`);
        return false;
    }
}

// The models that the Coordinator has for this computer (#617): { offers,
// error }. A computer on its own has none, and that is no error.
async function coordinatorOffers() {
    const r = await nodeCall((c) => c.coordinatorModels());
    if (r.success) return { offers: coordinatorModels.usable(r.data), error: '' };
    return { offers: [], error: r.status === 409 || r.status === 404 ? '' : `The models of your Coordinator can't be shown now: ${withNodeError(r).error}.` };
}

module.exports = { coordinatorOffers, modelSourceGate, modelSearchEnabled, SEARCH_OFF, thisComputer, freeDisk, nodeAdmissionOverride };
