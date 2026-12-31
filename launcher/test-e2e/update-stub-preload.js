// =============================================================================
// FILE: launcher/test-e2e/update-stub-preload.js
// PURPOSE:
//   Preload for update-notice.js: window.api with every name the real
//   preload exposes (NT_API_NAMES), each an empty success, except the
//   update calls, which report an update downloaded more than 24 hours ago,
//   and installUpdateNow, which only counts the clicks.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;
let restarts = 0;
let plan = { restart: false, from: 2, to: 5 };
const plans = [];
api.updatePlanGet = () => Promise.resolve({ success: true, ...plan });
api.updatePlanSet = (next) => { plan = { ...next }; plans.push(plan); return Promise.resolve({ success: true, ...plan }); };
api.testPlans = () => plans.map((p) => ({ ...p }));
api.getUpdateStatus = () => Promise.resolve({ downloaded: true, version: '9.9.9', notice: true });
api.updateStateGet = () => Promise.resolve({
    success: true, current: '1.0.0', enabled: true, reason: '', status: 'downloaded',
    version: '9.9.9', downloaded: true, notice: true, checkedAt: '2026-12-24T09:00:00Z',
});
api.installUpdateNow = () => { restarts += 1; return Promise.resolve({ success: true }); };
api.onUpdateStatus = () => {};
// With NT_MAJOR: a new major version waits for the person's word instead.
if (process.env.NT_MAJOR) {
    let update = { success: true, current: '1.4.0', enabled: true, reason: '', status: 'downloading', version: '1.5.0', next: '2.0.0', percent: 41, downloaded: false, notice: false, checkedAt: '2026-12-24T09:00:00Z' };
    const listeners = [];
    const wanted = [];
    api.getUpdateStatus = () => Promise.resolve({ downloaded: false, version: null, notice: false });
    api.updateStateGet = () => Promise.resolve({ ...update });
    api.onUpdateStatus = (f) => { listeners.push(f); };
    api.updateApprove = (version) => {
        wanted.push(version);
        update = { ...update, status: 'downloading', version, next: null, percent: 12 };
        for (const f of listeners) f({ status: 'available', version, next: null });
        return Promise.resolve({ success: true });
    };
    api.testTell = (tell) => { for (const f of listeners) f({ status: 'downloading', version: '1.5.0', next: '2.0.0', tell }); };
    api.testWanted = () => [...wanted];
}
// With NT_ORGANISATION: an organisation decides (#321). testRule changes its rule.
if (process.env.NT_ORGANISATION) {
    let rule = {};
    api.getUpdateStatus = () => Promise.resolve({ downloaded: false, version: null, notice: false });
    api.updateStateGet = () => Promise.resolve({ success: true, current: '1.4.0', enabled: true, reason: '', version: null, next: null, percent: null, downloaded: false, notice: false, checkedAt: '2026-12-24T09:00:00Z', ...rule });
    api.testRule = (next) => { rule = next; };
}
api.testRestarts = () => restarts;
contextBridge.exposeInMainWorld('api', api);
