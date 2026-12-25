// =============================================================================
// FILE: launcher/test-e2e/gpus-tab-stub-preload.js
// PURPOSE:
//   Preload for the test of the GPUs tab (gpus-tab.js in this folder). It
//   exposes every method of the real preload as an empty success, and stands
//   in for the main process: the graphics cards, which the test changes.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge, ipcRenderer } = require('electron');

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;

let gpus = { local: [], nodes: [], errors: [] };
api.getPlatformGPUs = () => Promise.resolve({ success: true, data: gpus });

contextBridge.exposeInMainWorld('api', api);
ipcRenderer.on('gpus:set', (_event, next) => {
    gpus = next;
    ipcRenderer.send('gpus:has');
});
