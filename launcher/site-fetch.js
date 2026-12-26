// =============================================================================
// FILE: launcher/site-fetch.js
// PURPOSE:
//   The one way the main process reads JSON from a model site's API
//   (hf-search.js for Hugging Face #308, modelscope-mirror.js for
//   ModelScope #313). makeSiteFetchJson({ host, siteName, fetch }) returns
//   fetchJson(url), which:
//     - asks https://<host> only: no other host, port, scheme or user info;
//     - refuses redirects (redirect: 'error'), so an answer can't send the
//       request on to another host;
//     - gives up after 15 s, and on an answer over 2 MiB (by its declared
//       length, then by the text read);
//     - throws "<siteName> answered HTTP <status>" for a status that is not
//       2xx.
//   fetch is Electron's net.fetch in the main process (the computer's proxy
//   settings), or a fake in the tests.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const MAX_ANSWER_BYTES = 2 * 1024 * 1024;
const TIMEOUT_MS = 15000;

function makeSiteFetchJson({ host, siteName, fetch = globalThis.fetch }) {
    const refused = `only https://${host} may be asked`;
    const tooLarge = `the answer from ${siteName} is too large`;
    return async function fetchJson(url) {
        let u;
        try { u = new URL(url); } catch (_) { throw new Error(refused); }
        if (u.protocol !== 'https:' || u.hostname !== host || u.port !== '' || u.username || u.password) {
            throw new Error(refused);
        }
        const res = await fetch(u.href, { redirect: 'error', signal: AbortSignal.timeout(TIMEOUT_MS), headers: { accept: 'application/json' } });
        if (!res.ok) throw new Error(`${siteName} answered HTTP ${res.status}`);
        const declared = Number(res.headers.get('content-length'));
        if (Number.isFinite(declared) && declared > MAX_ANSWER_BYTES) throw new Error(tooLarge);
        const text = await res.text();
        if (text.length > MAX_ANSWER_BYTES) throw new Error(tooLarge);
        return JSON.parse(text);
    };
}

module.exports = { makeSiteFetchJson, MAX_ANSWER_BYTES, TIMEOUT_MS };
