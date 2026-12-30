// =============================================================================
// FILE: launcher/main/node-agent.js
// PURPOSE:
//   The folders that the assistant on this computer may look into, and in
//   which of them it may change files after asking each time (#645).
//   The NODE keeps them and has the rules. The page never names a folder: a
//   new one comes from the window of the operating system, and one to take
//   away has to be in the list.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { dialog } = require('electron');
const { registerSafe, getWindow } = require('./context');
const { nodeCall, withNodeError } = require('./node');

const state = async () => withNodeError(await nodeCall((c) => c.agentState()));
const choose = async (folders, changes) => withNodeError(await nodeCall((c) => c.agentFolders(folders, changes)));

registerSafe('node-agent-get', state);

registerSafe('node-agent-add', async () => {
    const before = await state();
    if (!before.success) return before;
    if (!before.data.available) return { success: false, error: before.data.why };
    const { canceled, filePaths } = await dialog.showOpenDialog(getWindow(), {
        title: 'Folders that a model on this computer may look into', buttonLabel: 'Allow', properties: ['openDirectory', 'multiSelections'],
    });
    if (canceled || !filePaths.length) return { ...before, cancelled: true };
    return choose([...before.data.folders.map((f) => f.path), ...filePaths]);
});

registerSafe('node-agent-remove', async (_, path) => {
    const before = await state();
    if (!before.success) return before;
    const left = before.data.folders.map((f) => f.path).filter((p) => p !== path);
    return left.length === before.data.folders.length ? before : choose(left);
});

registerSafe('node-agent-changes', async (_, path, on) => {
    const before = await state();
    if (!before.success) return before;
    const { folders } = before.data;
    if (typeof on !== 'boolean' || !folders.some((f) => f.path === path)) return { success: false, error: 'this folder isn\'t in the list' };
    return choose(folders.map((f) => f.path), folders.filter((f) => (f.path === path ? on : f.changes)).map((f) => f.path));
});

registerSafe('node-agent-calls', async () => withNodeError(await nodeCall((c) => c.agentCalls())));
