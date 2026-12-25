// =============================================================================
// FILE: launcher/platform-nodes.js
// PURPOSE:
//   The computers that have joined the Coordinator, for the GPUs tab and the
//   dashboard: GET /nodes, turned into what the page shows. The list is the
//   Coordinator's own (enrolment and signed heartbeats, ADR-047).
//
//   Kept free of Electron, like coordinator-api.js, so it can be unit-tested.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { call } = require('./coordinator-api');

const count = (v) => (Number.isFinite(Number(v)) && Number(v) > 0 ? Math.round(Number(v)) : 0);

// The Coordinator's times are UTC, written without a zone.
function utc(time) {
    if (typeof time !== 'string' || !time) return null;
    return /(Z|[+-]\d\d:\d\d)$/.test(time) ? time : `${time}Z`;
}

function status(node) {
    if (!node.last_heartbeat) return 'waiting';
    if (!node.is_healthy) return 'offline';
    return node.draining ? 'draining' : 'online';
}

/** One entry of GET /nodes, as the page shows it. */
function view(node) {
    const used = Object.entries(node.gpu_utilization || {})
        .filter(([, v]) => Number.isFinite(Number(v)))
        .map(([index, v]) => ({ index: Number(index), percent: Math.round(Number(v)) }))
        .sort((a, b) => a.index - b.index);
    return {
        node_id: String(node.node_id),
        hostname: String(node.hostname || node.node_id),
        role: node.role === 'rpc_worker' ? 'GPU worker' : 'NODE',
        status: status(node),
        gpu_count: count(node.gpu_count),
        vram_mb: count(node.vram_total_mb),
        utilisation: used,
        addresses: (Array.isArray(node.rpc_backends) ? node.rpc_backends : []).map(String),
        last_seen: utc(node.last_heartbeat),
    };
}

/** { nodes, error }: the computers, by name, or why the list can't be shown. */
async function readNodes(deps) {
    const r = await call(deps, 'GET', '/nodes');
    if (!r.ok) return { nodes: [], error: r.error };
    const list = r.data && Array.isArray(r.data.nodes) ? r.data.nodes : null;
    if (!list) return { nodes: [], error: 'The Coordinator\'s answer has no list of computers.' };
    const nodes = list.filter((n) => n && typeof n === 'object' && n.node_id !== undefined).map(view);
    nodes.sort((a, b) => a.hostname.localeCompare(b.hostname));
    return { nodes, error: null };
}

module.exports = { readNodes };
