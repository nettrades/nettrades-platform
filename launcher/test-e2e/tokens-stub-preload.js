// =============================================================================
// FILE: launcher/test-e2e/tokens-stub-preload.js
// PURPOSE:
//   Preload for the Tokens tab test (tokens-tab.js). Like csp-stub-preload.js
//   it exposes every method of the real preload as an empty success, and
//   replaces the Tokens tab's five with fakes that answer like the main
//   process (enrolment-tokens.js) and record every call and its arguments,
//   so the test can check that the page sends only ids and choices.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');

const TOKEN = process.env.NT_TEST_JOIN_TOKEN;
const PIN = process.env.NT_TEST_PIN;
const calls = [];
const record = (name, args) => calls.push({ name, args: JSON.parse(JSON.stringify(args)) });

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;

const OPEN = { id: 5, role: 'rpc_worker', created_by: 'service', created_at: '2026-12-24T09:00:00+00:00', expires_at: '2026-12-25T09:00:00+00:00', used_at: null, used_by_node_key: null, revoked_at: null, revoked_by: '', state: 'open' };
const USED = { ...OPEN, id: 4, state: 'used', used_at: '2026-12-24T09:30:00+00:00', used_by_node_key: 'nd-0123456789abcdef' };

api.listTokens = (...args) => {
    record('listTokens', args);
    const all = Boolean(args[0] && args[0].includeClosed);
    return Promise.resolve({ success: true, tokens: all ? [OPEN, USED] : [OPEN] });
};
api.createToken = (...args) => {
    record('createToken', args);
    return Promise.resolve({ success: true, id: 7, role: 'rpc_worker', expires_at: '2026-12-24T11:00:00+00:00', kind: 'join', token: TOKEN, ca_pin: PIN });
};
api.revokeToken = (...args) => { record('revokeToken', args); return Promise.resolve({ success: true, id: args[0] }); };
api.saveEnrolmentToken = (...args) => { record('saveEnrolmentToken', args); return Promise.resolve({ success: true }); };
api.forgetEnrolmentToken = (...args) => { record('forgetEnrolmentToken', args); return Promise.resolve({ success: true }); };

contextBridge.exposeInMainWorld('api', api);
contextBridge.exposeInMainWorld('__tokenCalls', () => calls.slice());
