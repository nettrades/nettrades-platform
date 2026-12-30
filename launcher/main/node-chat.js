// =============================================================================
// FILE: launcher/main/node-chat.js
// PURPOSE:
//   A chat with the model on this computer, written as it arrives (#347).
//   With files: true it may look into the folders that the person chose
//   (#645), with code: true run code in the NODE's sandbox (#648), and with programs: ['notes'] use those programs with tools (#646).
//   The NODE has the rules for all.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { registerSafe, logInfo } = require('./context');
const { streamTo } = require('./chat-streams');
const { startNodeDaemon, forgetDaemon, chatBegan, chatEnded } = require('./node');
const { nodeAdmissionGate } = require('./node-models');
const { isName } = require('../tool-programs');

registerSafe('node-chat-stream', async (event, id, asked) => {
    if (!asked || typeof asked !== 'object' || Array.isArray(asked)) return { success: false, error: 'chat body must be an object' };
    const { files, documents, code, programs = [], ...body } = asked;
    if (!Array.isArray(programs) || !programs.every(isName)) return { success: false, error: 'invalid programs' };
    const use = { files: files === true, documents: documents === true, code: code === true, programs };
    // A chat naming a model the daemon has not loaded makes it load that
    // model: the VRAM admission check first, as for node-chat (#28).
    if (typeof body.model === 'string' && body.model) {
        const refused = await nodeAdmissionGate(body.model);
        if (refused) return refused;
    }
    const send = (client, how) => (use.files || use.documents || use.code || programs.length ? client.agentStream(body, use, how) : client.chatStream(body, how));
    chatBegan(); // an automatic update never restarts mid-answer
    try {
        const r = await streamTo(event.sender, id, async (how) => {
            const h = await startNodeDaemon();
            const answer = await send(h.client, how);
            if (answer.status !== 401 || how.began() || answer.content) return answer;
            // The token changed (service reinstalled, keychain reset):
            // choose it again once, as nodeCall does.
            forgetDaemon();
            return send((await startNodeDaemon()).client, how);
        });
        if (r.stopped) logInfo(`[node] chat stopped by the user after ${r.content.length} characters`);
        else if (!r.success) logInfo(`[node] streamed chat failed: ${String(r.error).slice(0, 200)}`);
        return r;
    } finally {
        chatEnded();
    }
});
