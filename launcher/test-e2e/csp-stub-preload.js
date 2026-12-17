// =============================================================================
// FILE: launcher/test-e2e/csp-stub-preload.js
// PURPOSE:
//   Preload for the CSP smoke test (csp-smoke.js). It exposes window.api with
//   every method name the real preload.js exposes; each call resolves to an
//   empty success, so the page can render every tab without a daemon,
//   Docker or a Coordinator. The names are passed in by csp-smoke.js through
//   the NT_API_NAMES environment variable.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;
contextBridge.exposeInMainWorld('api', api);
