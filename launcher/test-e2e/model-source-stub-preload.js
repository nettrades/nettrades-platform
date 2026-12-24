// =============================================================================
// FILE: launcher/test-e2e/model-source-stub-preload.js
// PURPOSE:
//   Preload for model-source-screen.js: window.api with every name the real
//   preload exposes (NT_API_NAMES), each an empty success, except the
//   catalogue and the policy, which report the model source in
//   NT_MODEL_SOURCE, and nodeCatalogDownload, which only counts the calls.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;
const source = process.env.NT_MODEL_SOURCE;
const text = {
    cache: 'Your organisation gets models only from its Coordinator\'s model cache. Downloads from the internet are switched off on this computer.',
    catalogue: 'Your organisation allows only models from the NETTRADES catalogue on this computer.',
}[source] || '';
let downloads = 0;
api.nodeCatalog = () => Promise.resolve({
    success: true, dockerAvailable: false, dockerOnly: [], modelSource: source, modelSourceText: text,
    entries: [{ id: 'm1', name: 'Test model', quant: 'Q4', filename: 'm1.gguf', verified: true, approx_size_bytes: 1e9,
        badge: 'green', downloaded: false, message: '', sources: [{ id: 'hf', label: 'Hugging Face' }] }],
});
api.nodePolicyGet = () => Promise.resolve({ success: true, data: {
    operational_mode: 'sovereign', api_formats: { chat_completions: true, responses: false, messages: false },
    model_source: source, enrolled: true, local: {},
    organisation: { operational_mode: 'sovereign', api_formats: { chat_completions: true }, model_source: source } } });
api.nodeCatalogDownload = () => { downloads += 1; return Promise.resolve({ success: false, error: 'stub' }); };
api.testDownloads = () => downloads;
contextBridge.exposeInMainWorld('api', api);
