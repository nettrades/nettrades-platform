// =============================================================================
// FILE: launcher/test-e2e/sign-in-stub-preload.js
// PURPOSE:
//   Stands in for the main process in sign-in.js (this folder): a sign-in
//   that ends when the test says so.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [], languages: [], words: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;
const calls = [];
let now = { success: true, address: 'https://ai.example.org', waiting: false, ended: '', person: null, organisation: '', remembered: true };
let answer = null;
let tell = () => {};
api.signInState = () => Promise.resolve({ ...now });
api.signInBegin = (address) => { calls.push(['begin', address]); return new Promise((r) => { answer = r; }); };
api.signInCancel = () => { calls.push(['cancel']); answer?.({ success: false, error: 'it was cancelled' }); return Promise.resolve({ success: true }); };
api.signOut = () => { calls.push(['out']); now = { ...now, person: null }; return Promise.resolve({ ...now, told: false }); };
api.onSignIn = (f) => { tell = f; return () => {}; };
// "Confirm that it's you", before a step that needs a recent sign-in.
let confirm = () => {};
let confirmed = null;
api.onConfirmPerson = (f) => { confirm = f; return () => {}; };
api.confirmPersonBegin = () => { calls.push(['confirm']); return new Promise((r) => { confirmed = r; }); };
api.confirmPersonEnd = (yes) => { calls.push(['confirm-end', yes]); return Promise.resolve({ success: true }); };
contextBridge.exposeInMainWorld('api', api);
contextBridge.exposeInMainWorld('stand', {
    calls: () => calls.map((c) => [...c]),
    signedIn: (person) => { now = { ...now, person, organisation: 'ai.example.org', ended: '' }; answer({ ...now }); },
    confirm: () => confirm(),
    confirmed: (r) => confirmed(r),
    refuse: (error) => answer({ success: false, error }),
    end: (ended) => { now = { ...now, person: null, ended }; tell({ ...now }); },
});
