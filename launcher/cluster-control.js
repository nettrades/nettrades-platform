// =============================================================================
// FILE: launcher/cluster-control.js
// PURPOSE:
//   The RPC cluster of the Coordinator that this Launcher administers, for
//   the Cluster tab (#480), in the main process: what it is doing now, and
//   starting and stopping it (/rpc-clusters, src/core/app.py).
//
//   A cluster splits one model across the graphics cards of several
//   computers. The Coordinator says at once whether they could hold the
//   model. Loading it takes from seconds to minutes: the tab asks again
//   until it is ready.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { call } = require('./coordinator-api');

// A start waits for the Coordinator's current look at the engine, and that
// one waits for an engine that hangs.
const SWITCH_WITHIN_MS = 30_000;

/**
 * The cluster that the page shows: the one that is started, otherwise the
 * first one. data is null while the Coordinator has none.
 * deps: as for call() in coordinator-api.js.
 */
async function readCluster(deps) {
    const r = await call(deps, 'GET', '/rpc-clusters');
    if (!r.ok) return { success: false, error: r.error };
    const clusters = (r.data && r.data.clusters) || [];
    return { success: true, data: clusters.find((c) => c.running) || clusters[0] || null };
}

/** What the page's buttons ask for: { id, on }. One that runs is started again. */
async function switchCluster(deps, { id, on } = {}) {
    if (!Number.isInteger(id) || id < 1 || typeof on !== 'boolean') return { success: false, error: 'No cluster was named.' };
    const r = await call({ ...deps, waitMs: SWITCH_WITHIN_MS }, 'POST', `/rpc-clusters/${id}/${on ? 'start' : 'stop'}`);
    return r.ok ? { success: true, data: r.data } : { success: false, error: r.error };
}

module.exports = { readCluster, switchCluster };
