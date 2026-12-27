// =============================================================================
// FILE: launcher/main/coordinator-chat.js
// PURPOSE:
//   A chat with a model of the organisation, through its Coordinator (#620):
//   which models it offers, and an answer as it is written. The Coordinator
//   decides which computer answers and says so with the answer. Its key stays
//   here; the page sends the chat and gets text.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const http = require('node:http');
const https = require('node:https');
const coordinatorApi = require('../coordinator-api');
const { readChat } = require('../chat-stream');
const { registerSafe, logInfo } = require('./context');
const { streamTo } = require('./chat-streams');
const { keyDeps } = require('./coordinator');

// A chat of somebody who is signed in belongs to a conversation that the
// Coordinator keeps; the chat screen can't do that yet, so it uses the key.

// The Coordinator itself gives up on a model that writes nothing for two
// minutes, and says so.
const PATIENCE_MS = 150_000;

// The models that a person can choose from, by the administrator's rule. The
// first one answers when nobody chooses.
registerSafe('coordinator-models', async () => {
    const r = await coordinatorApi.call(keyDeps(), 'GET', '/v1/models');
    if (!r.ok) return { success: false, error: r.error };
    const { data, default_model: standard } = r.data || {};
    const models = (Array.isArray(data) ? data : []).map((m) => m && m.id).filter((id) => typeof id === 'string');
    return { success: true, models, standard: typeof standard === 'string' ? standard : '' };
});

registerSafe('coordinator-chat-stream', async (event, id, { model, messages, temperature } = {}) => {
    const { baseUrl, apiKey, person } = keyDeps();
    const url = new URL(`${baseUrl}/v1/chat/completions`);
    const r = await streamTo(event.sender, id, (how) => readChat({
        ...how, who: 'the Coordinator', needsEnd: true, firstMs: PATIENCE_MS, idleMs: PATIENCE_MS,
        impl: url.protocol === 'https:' ? https : http,
        to: { host: url.hostname.replace(/^\[|\]$/g, ''), port: url.port || undefined, path: url.pathname },
        headers: coordinatorApi.whoAsks({ apiKey, person }),
        body: { messages, ...(model && { model }), ...(Number.isFinite(temperature) && { temperature }), nettrades: { answered_by: true } },
    }));
    if (!r.success && !r.stopped) logInfo(`[coordinator] no complete answer: ${String(r.error).slice(0, 200)}`);
    return r;
});
