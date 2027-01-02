// =============================================================================
// FILE: launcher/main/coordinator-chat.js
// PURPOSE:
//   A chat with the models and the agents of the organisation, through its
//   Coordinator (#620): which models it offers, the person's chats that it
//   keeps, and an answer as it is written. The Coordinator decides which
//   computer answers and says so with the answer.
//
//   Somebody who is signed in asks as themselves, and the Coordinator keeps
//   their chats (organisation-chats.js). A Launcher that runs from the
//   Coordinator's own folder without a sign-in asks with its key; nobody
//   keeps those. The sign-in and the key stay here: the page sends the chat
//   and gets text.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const coordinatorApi = require('../coordinator-api');
const chats = require('../organisation-chats');
const questionFiles = require('../question-files');
const { registerSafe, logInfo } = require('./context');
const { streamTo } = require('./chat-streams');
const { coordinatorDeps } = require('./coordinator');

// The models that a person can choose from, by the administrator's rule, and
// for somebody who is signed in the workspaces that they can ask in. The first
// model answers when nobody chooses.
registerSafe('coordinator-models', async (_evt, workspace) => {
    const deps = coordinatorDeps();
    const mine = deps.session ? await chats.workspaces(deps) : {};
    if (mine.success === false) return { ...mine, signedIn: true };
    const { workspaces = [] } = mine;
    const chosen = workspaces.some((w) => w.id === workspace) ? workspace : mine.workspace || '';
    const r = await coordinatorApi.call(chats.inWorkspace(deps, chosen), 'GET', '/v1/models');
    if (!r.ok) return { success: false, error: r.error, signedIn: !!deps.session };
    const { data, default_model: standard } = r.data || {};
    const models = (Array.isArray(data) ? data : []).map((m) => m && m.id).filter((id) => typeof id === 'string');
    return { success: true, models, standard: typeof standard === 'string' ? standard : '', signedIn: !!deps.session, workspaces, workspace: chosen };
});

// What the Coordinator keeps of this person's chats. A key has none.
const mine = (does) => async (_evt, ...args) => {
    const deps = coordinatorDeps();
    return deps.session ? does(deps, ...args) : { success: false, error: 'you are not signed in to your organisation' };
};
registerSafe('organisation-chats', mine(chats.list));
registerSafe('organisation-chats-search', mine(chats.search));
registerSafe('organisation-chat', mine(chats.read));
registerSafe('organisation-chat-delete', mine(chats.remove));
registerSafe('organisation-chat-files', mine(chats.files));

// A document that somebody added to a question: the Coordinator reads it.
registerSafe('organisation-file-text', (_evt, name, bytes) => questionFiles.read(coordinatorDeps(), name, bytes));

registerSafe('coordinator-chat-stream', async (event, id, asked) => {
    const deps = coordinatorDeps();
    const { model, agents, temperature, messages, chat } = asked || {};
    const r = await streamTo(event.sender, id, (how) => chats.ask(deps, { model, agents, temperature, messages, chat: deps.session ? chat : null }, how));
    if (!r.success && !r.stopped) logInfo(`[coordinator] no complete answer: ${String(r.error).slice(0, 200)}`);
    return r;
});
