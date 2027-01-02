// =============================================================================
// FILE: launcher/main/node-chats.js
// PURPOSE:
//   The chats that the NODE keeps on this computer (#9). The page names one
//   by its ID; what it sends is checked here and again by the NODE. Nothing of
//   a chat is logged.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { registerSafe } = require('./context');
const { nodeCall } = require('./node');
const { isId, isInstructions } = require('../saved-check');

const refused = { success: false, error: 'invalid conversation' };

registerSafe('node-conversations', async (_, { before, id, limit } = {}) => {
    if (before !== undefined && !(typeof before === 'string' && isId(id))) return refused;
    if (!Number.isInteger(limit)) return refused;
    return nodeCall((c) => c.conversations({ before, id, limit }));
});

registerSafe('node-conversation', async (_, id) => (isId(id) ? nodeCall((c) => c.conversation(id)) : refused));

registerSafe('node-conversation-save', async (_, id, body) => {
    if (!isId(id) || !body || !Number.isInteger(body.from) || typeof body.title !== 'string' || !Array.isArray(body.messages)) return refused;
    // What the model is told in this chat (#296); left out, it stays as it is.
    const { instructions } = body;
    if (instructions !== undefined && !isInstructions(instructions)) return refused;
    return nodeCall((c) => c.conversationSave(id, { from: body.from, title: body.title, messages: body.messages, ...(instructions && { instructions: { name: instructions.name, text: instructions.text } }) }));
});

registerSafe('node-conversation-delete', async (_, id) => (isId(id) ? nodeCall((c) => c.conversationDelete(id)) : refused));

registerSafe('node-conversations-delete', async () => nodeCall((c) => c.conversationsDelete()));
