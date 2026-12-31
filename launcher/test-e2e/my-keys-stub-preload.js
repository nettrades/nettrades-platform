// =============================================================================
// FILE: launcher/test-e2e/my-keys-stub-preload.js
// PURPOSE:
//   Stands in for the main process and a Coordinator in my-keys.js (this
//   folder): somebody who is signed in or not, and their keys.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');

const EVIL = "<img src=x onerror=\"document.title='owned'\">";
const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [], languages: [], words: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;
const asked = [];
const keys = [];
let person = null;
let refusal = null; // { status, detail } for the next change
api.signInState = () => Promise.resolve({ success: true, address: '', waiting: false, ended: '', organisation: person ? 'ai.example.org' : '', remembered: true, person });
const good = (data, status = 200) => ({ ok: true, status, data });
api.coordinatorRequest = async ({ method, path, body }) => {
    asked.push([method, path, body]);
    const at = path.split('?')[0];
    if (at === '/identity/me') return good({ principal_id: 'prn_1', default_workspace_id: 'wsp_1', workspace_names: { wsp_1: `Team ${EVIL}` } });
    if (at === '/my-connections') return good({ connections: [] });
    if (at === '/connected-changes') return good({ changes: [], next: null });
    if (method === 'GET') return good({ keys: [...keys], many: false, next: null, may_make: true, administers: false, max_days: 365, base_url: 'https://ai.example.org/api/v1' });
    if (refusal) { const { status, detail } = refusal; refusal = null; return { ok: false, status, data: { detail }, error: detail }; }
    if (at.endsWith('/revoke')) { keys.length = 0; return good({}); }
    keys.push({ key_id: `key_${'3'.repeat(26)}`, name: body.name, scopes: body.scopes, last4: 'WXYZ', workspace_id: 'wsp_1', workspace_name: 'Team', owner_name: 'Mia', created_at: '2026-12-01T00:00:00Z', expires_at: '2027-12-01T00:00:00Z', revoked: false, in_use: true, total_requests: 0, last_used_at: null });
    return good({ ...keys[0], key: 'ntk_c_shown-once-WXYZ' }, 201);
};
contextBridge.exposeInMainWorld('api', api);
contextBridge.exposeInMainWorld('stand', {
    asked: () => JSON.parse(JSON.stringify(asked)),
    enter: () => { person = { id: 'prn_1', name: `Mia ${EVIL}`, email: 'mia@example.org', roles: ['member'], leads: false }; },
    refuse: (status, detail) => { refusal = { status, detail }; },
});
