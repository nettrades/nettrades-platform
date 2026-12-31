// =============================================================================
// FILE: launcher/main/connected-tools.js
// PURPOSE:
//   Lets a chat with the model on this computer ask the systems that the
//   person's organisation connected (#829). connected-tools.js does the work;
//   this file knows who is signed in. node-chat.js needs no Coordinator, so
//   it gets this way from here.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { registerSafe } = require('./context');
const { coordinatorDeps } = require('./coordinator');
const { useOrganisation } = require('./node-chat');
const { askPerson } = require('./node-questions');
const connectedTools = require('../connected-tools');

useOrganisation((asked) => connectedTools.chat({ ...asked, deps: coordinatorDeps, askPerson }));

// What is connected, for the switch above the chat.
registerSafe('connected-tools', async () => {
    const r = await connectedTools.offered(coordinatorDeps());
    return r.success ? { success: true, tools: r.tools.map(({ title, systems }) => ({ title, systems })) } : r;
});
