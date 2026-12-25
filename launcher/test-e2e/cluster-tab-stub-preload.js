// =============================================================================
// FILE: launcher/test-e2e/cluster-tab-stub-preload.js
// PURPOSE:
//   Preload for the test of the Cluster tab (cluster-tab.js in this folder).
//   It exposes every method of the real preload as an empty success, and
//   stands in for the main process: the cluster of a Coordinator, which the
//   test changes, and a record of what the page asked to start and stop.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge, ipcRenderer } = require('electron');

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;

const asked = [];
let looks = 0;
let state = { success: true, data: null };
let answer = { success: true };

api.getClusterState = () => { looks += 1; return Promise.resolve(state); };
api.switchCluster = (what) => { asked.push(JSON.parse(JSON.stringify(what))); return Promise.resolve(answer); };

contextBridge.exposeInMainWorld('api', api);
contextBridge.exposeInMainWorld('__cluster', {
    asked: () => asked.slice(),
    looks: () => looks,
});
ipcRenderer.on('cluster:set', (_event, next) => {
    if ('state' in next) state = next.state;
    if (next.answer) answer = next.answer;
    ipcRenderer.send('cluster:has');
});
