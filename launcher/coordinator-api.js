// =============================================================================
// FILE: launcher/coordinator-api.js
// PURPOSE:
//   One request from the main process to the Coordinator's API, with the
//   service key from the .env file, for the screens of an administrator:
//   enrolment-tokens.js and mode-control.js.
//
//   The page never receives the key. An error is a short message that never
//   repeats a request header: the Coordinator's own words, or the kind of
//   network failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const NO_ANSWER_AFTER_MS = 10_000;

/**
 * deps: { fetch, baseUrl, apiKey }. A promise of { ok: true, status, data },
 * or { ok: false, error, status, data } where status and data are missing
 * when the Coordinator didn't answer.
 */
async function call(deps, method, path, body) {
    if (!deps.apiKey) {
        return { ok: false, error: 'The Coordinator\'s service key is not set (LANGGRAPH_API_KEY in the .env file).' };
    }
    const headers = { 'X-API-Key': deps.apiKey, Accept: 'application/json' };
    const init = { method, headers, signal: AbortSignal.timeout(NO_ANSWER_AFTER_MS) };
    if (body !== undefined) {
        headers['Content-Type'] = 'application/json';
        init.body = JSON.stringify(body);
    }
    let resp;
    try {
        resp = await deps.fetch(`${deps.baseUrl}${path}`, init);
    } catch (e) {
        const why = (e && (e.cause && e.cause.code)) || (e && e.name) || 'network error';
        return { ok: false, error: `The Coordinator can't be reached (${String(why).slice(0, 60)}).` };
    }
    let data = null;
    try {
        data = await resp.json();
    } catch (_) {
        data = null;
    }
    if (!resp.ok) {
        const detail = data && typeof data.detail === 'string' ? data.detail.slice(0, 300) : '';
        return { ok: false, status: resp.status, data, error: detail || `The Coordinator answered HTTP ${resp.status}.` };
    }
    return { ok: true, status: resp.status, data };
}

module.exports = { call };
