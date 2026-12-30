// =============================================================================
// FILE: launcher/test-e2e/nodes-stand-in.js
// PURPOSE:
//   A stand-in for the Coordinator's /node-policy (src/core/node_policy.py),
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
    function answer(method, _path, body) {
        if (method === 'PUT') {
            const sent = JSON.parse(body);
            asked.push(sent);
            if (sent.mode_lapse_seconds > 3600) return [{ detail: `too long ${mark}` }, 422];
            now = { ...now, ...sent };
        }
        return [now];
    }
    return { answer, asked };
};
