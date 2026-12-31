// =============================================================================
// FILE: launcher/main/node-chat.js
// PURPOSE:
//   A chat with the model on this computer, written as it arrives (#347).
//   With files: true it may look into the folders that the person chose
//   (#645), with code: true run code in the NODE's sandbox (#648), and with programs: ['notes'] use those programs with tools (#646).
//   The NODE has the rules for all. With organisation: true it may ask the
//   systems that the organisation connected (#829, connected-tools.js); for
//   those the Coordinator has the rules.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { registerSafe, logInfo } = require('./context');
const { streamTo } = require('./chat-streams');
const { startNodeDaemon, forgetDaemon, chatBegan, chatEnded } = require('./node');
const { nodeAdmissionGate } = require('./node-models');
const { coordinatorDeps } = require('./coordinator');
const { isName } = require('../tool-programs');
const connectedTools = require('../connected-tools');

// What the person's organisation has connected, for the switch above the chat.
registerSafe('connected-tools', async () => {
    const r = await connectedTools.offered(coordinatorDeps());
    return r.success ? { success: true, tools: r.tools.map(({ title, systems }) => ({ title, systems })) } : r;
});

registerSafe('node-chat-stream', async (event, id, asked) => {
    if (!asked || typeof asked !== 'object' || Array.isArray(asked)) return { success: false, error: 'chat body must be an object' };
    const { files, documents, code, organisation, programs = [], ...body } = asked;
    if (!Array.isArray(programs) || !programs.every(isName)) return { success: false, error: 'invalid programs' };
    const use = { files: files === true, documents: documents === true, code: code === true, programs };
    // A chat naming a model the daemon has not loaded makes it load that
    // model: the VRAM admission check first, as for node-chat (#28).
    if (typeof body.model === 'string' && body.model) {
        const refused = await nodeAdmissionGate(body.model);
        if (refused) return refused;
    }
    const tools = use.files || use.documents || use.code || programs.length > 0;
    // The token can have changed (service reinstalled, keychain reset): then
    // the NODE refuses before it does anything. Choose it again once, as
    // nodeCall does.
    const send = async (does) => {
        const answer = await does((await startNodeDaemon()).client);
        if (answer.status !== 401) return answer;
        forgetDaemon();
        return does((await startNodeDaemon()).client);
    };
    chatBegan(); // an automatic update never restarts mid-answer
    try {
        const r = await streamTo(event.sender, id, (how) => {
            if (organisation === true) return connectedTools.chat({ body, use, deps: coordinatorDeps, how, send: (request, h) => send((client) => client.agentRequest(request, h)) });
            return send((client) => (tools ? client.agentStream(body, use, how) : client.chatStream(body, how)));
        });
        if (r.stopped) logInfo(`[node] chat stopped by the user after ${r.content.length} characters`);
        else if (!r.success) logInfo(`[node] streamed chat failed: ${String(r.error).slice(0, 200)}`);
        return r;
    } finally {
        chatEnded();
    }
});
