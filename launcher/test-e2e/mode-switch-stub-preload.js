// =============================================================================
// FILE: launcher/test-e2e/mode-switch-stub-preload.js
// PURPOSE:
//   Preload for the test of the three mode buttons (mode-switch.js in this
//   folder). It exposes every method of the real preload as an empty success,
//   and stands in for the main process: the mode of a Coordinator and the
//   policy of a NODE, which the test can change, and a record of what the
//   page asked to switch.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;

const asked = [];
let organisation = { success: true, scope: 'organisation', data: { mode: 'sovereign', changed_by: '', changed_by_name: '', changed_at: null, connected: { marketplace: [], external: [] } } };
let policy = { operational_mode: 'sovereign', enrolled: false, api_formats: { chat_completions: true, responses: false, messages: false }, local: {} };
let answer = { success: true };

api.operationalModeGet = () => Promise.resolve(organisation || { ...{ success: true, data: policy }, scope: 'computer' });
api.nodeAgentGet = () => Promise.resolve({ success: true, data: { available: true, why: '', folders: [] } });
api.nodePolicyGet = () => Promise.resolve({ success: true, data: policy });
api.operationalModeSet = (req) => {
    asked.push(JSON.parse(JSON.stringify(req)));
    if (answer.success && req.scope === 'organisation') {
        organisation = { ...organisation, data: { ...organisation.data, mode: req.mode, changed_by: 'service:Ada', changed_by_name: 'Ada <b>L.</b>', changed_at: '2026-12-24T12:00:00+00:00' } };
    } else if (answer.success) policy = { ...policy, operational_mode: req.mode, local: { operational_mode: req.mode } };
    return Promise.resolve(answer);
};

contextBridge.exposeInMainWorld('api', api);
contextBridge.exposeInMainWorld('__mode', {
    asked: () => asked.slice(),
    set: (state) => {
        if ('organisation' in state) organisation = state.organisation;
        if (state.policy) policy = state.policy;
        if (state.answer) answer = state.answer;
    },
});
