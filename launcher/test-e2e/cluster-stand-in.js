// =============================================================================
// FILE: launcher/test-e2e/cluster-stand-in.js
// PURPOSE:
//   A stand-in for /rpc-clusters, /rpc-models and /nodes of src/core/app.py, for
//   the screens' tests: a Coordinator with three computers for a cluster and one
//   for something else, two models, and no cluster yet. mark is put into every
//   text that comes from elsewhere.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function clusterStandIn(mark = '') {
    const asked = []; // every change: [method, path, body]
    const node = (node_id, hostname, vram_total_mb, more) => ({ node_id, hostname: `${hostname}${mark}`, role: 'rpc_worker', is_healthy: true, vram_total_mb, ...more });
    const now = {
        clusters: [], may_change: true, refuse: null,
        nodes: [node('w1', 'desk-1', 16384), node('w2', 'desk-2', 24576), node('w3', 'desk-3', 16384, { is_healthy: false }), node('g1', 'studio', 49152, { role: 'worker' })],
        models: [{ file: 'big.gguf', name: 'big-model', needs_mb: 36864 }, { file: 'small.gguf', name: 'small-model', needs_mb: 8192 }],
        unusable: [{ file: `find${mark}.gguf`, why_not: 'this model is for searching in documents, not for chat' }],
    };
    const shown = (c) => ({ ...c, model: (now.models.find((m) => m.file === c.model_file) || {}).name || '', computers: c.members.map((key) => { const n = now.nodes.find((x) => x.node_id === key); return { node_key: key, name: n.hostname, memory_mb: n.vram_total_mb, online: n.is_healthy }; }) });
    function answer(method, path, body) {
        const [, what, id] = path.split('/');
        if (method === 'GET') return [{ nodes: { nodes: now.nodes }, 'rpc-models': { models: now.models, unusable: now.unusable }, 'rpc-clusters': { clusters: now.clusters.map(shown), may_change: now.may_change } }[what]];
        asked.push([method, path, body]);
        if (now.refuse && now.refuse(method, path)) return [{ detail: `not this time ${mark}` }, 409];
        if (method === 'POST') { now.clusters.push({ id: 8, name: body.name, model_file: body.model_file || '', members: [], running: false }); return [shown(now.clusters.at(-1)), 201]; }
        const cluster = now.clusters.find((c) => c.id === Number(id));
        if (method === 'DELETE') now.clusters.splice(now.clusters.indexOf(cluster), 1);
        else Object.assign(cluster, body.node_keys ? { members: body.node_keys } : body);
        return [shown(cluster)];
    }
    return { answer, asked, now };
};
