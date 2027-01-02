// =============================================================================
// FILE: launcher/test-e2e/nodes-stand-in.js
// PURPOSE:
//   A stand-in for the Coordinator's /node-policy (src/core/node_policy.py), for
//   PUT /nodes/{key}/answers and for the two computers that it is about (#611, #939),
//   for the screens' tests. mark is put into the text that comes from a person.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function nodesStandIn(mark = '') {
    const asked = []; // every body that was sent
    let now = {
        api_formats: { chat_completions: true, responses: false, messages: false }, mode_lapse_seconds: 900, model_source: 'catalogue',
        agent_tools: false,
        agent_changes: false,
        agent_servers: [{ command: '/opt/old', args: [mark] }],
        own_models: { choice: 'listed', models: [{ name: `Our own ${mark}`, sha256: 'a'.repeat(64) }] },
        changed_by: 'Ada', changed_at: '2026-12-26T10:00:00Z',
    };
    // The first one answers for other people, the second one doesn't.
    const computers = [['1', 'desk-7', true], ['2', 'desk-8', false]].map(([n, hostname, answers]) => (
        { node_id: `nd-${n.repeat(16)}`, hostname: `${hostname}${mark}`, role: 'spoke', is_healthy: answers, vram_total_mb: 8192, answers, keeps_model: null, standby: null }));
    // What they can keep ready.
    const models = [{ sha256: 'c'.repeat(64), name: `small-model${mark}` }];
    const engine = () => ({ engine: 'Computers', kind: 'computers', models: ['small-model'], usable: true, why_not: null, places: computers.filter((c) => c.answers && c.is_healthy).length });
    function answer(method, path, body) {
        const which = /^\/nodes\/(nd-[0-9a-f]{16})\/answers$/.exec(path);
        if (which) {
            const sent = JSON.parse(body);
            asked.push([which[1], sent]);
            const one = computers.find((c) => c.node_id === which[1]);
            if (!one) return [{ detail: `no such computer ${mark}` }, 404];
            one.answers = sent.on;
            if ('model' in sent) [one.keeps_model, one.standby] = [sent.model, sent.model && 'ready'];
            return [{ node_key: one.node_id, on: one.answers }];
        }
        if (method === 'PUT') {
            const sent = JSON.parse(body);
            asked.push(sent);
            if (sent.mode_lapse_seconds > 3600) return [{ detail: `too long ${mark}` }, 422];
            now = { ...now, ...sent };
        }
        return [now];
    }
    return { answer, asked, computers, models, engine };
};
