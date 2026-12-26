// =============================================================================
// FILE: launcher/test-e2e/model-rule-stub-preload.js
// PURPOSE:
//   Preload for the test of "Which model answers?" (model-rule.js in this
//   folder). It exposes every method of the real preload as an empty success,
//   and stands in for the main process of a Launcher that administers a
//   Coordinator (rules-stand-in.js), or none.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');
const { rulesCoordinator } = require('./rules-stand-in');

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;

const coordinator = rulesCoordinator({ person: 'Ada <b>L.</b>' });
let administers = false;
let down = '';

const own = { operational_mode: 'sovereign', enrolled: false, api_formats: { chat_completions: true, responses: false, messages: false }, local: {} };
const organisation = { mode: 'sovereign', changed_by: '', changed_by_name: '', changed_at: null, connected: { marketplace: [], external: [] } };
api.nodePolicyGet = () => Promise.resolve({ success: true, data: own });
api.operationalModeGet = () => Promise.resolve(administers ? { success: true, scope: 'organisation', data: organisation } : { success: true, scope: 'computer', data: own });
api.coordinatorRequest = async ({ method, path, body }) => {
    if (down) return { ok: false, error: down };
    const { status, data } = coordinator.answer(method, path, body);
    return { ok: status < 400, status, data };
};

contextBridge.exposeInMainWorld('api', api);
contextBridge.exposeInMainWorld('__rules', {
    asked: coordinator.asked, changesAsked: coordinator.changesAsked, elsewhere: coordinator.elsewhere,
    administers: (is) => { administers = is; },
    down: (why) => { down = why; },
});
