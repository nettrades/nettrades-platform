// =============================================================================
// FILE: launcher/test-e2e/models-stand-in.js
// PURPOSE:
//   A stand-in for src/core/routes/model_store.py and the server's program
//   behind it, for the screens' tests: two models on the server, one of them in
//   use, two to download, and one that a search finds. come() is the server's visit. mark is put into
//   every text that comes from elsewhere.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function modelsStandIn(mark = '') {
    const asked = []; // every change: [method, body]
    const offer = (id, name, bytes) => ({ id, name, quant: 'Q4_K_M', maker: 'Example (Germany)', licence: 'Apache-2.0', about: `Good answers. ${mark}`, recommended: true, file: `${id}.gguf`, bytes, sha256: id[0].repeat(64) });
    const speech = (id, name, bytes, here) => ({ id, name, maker: 'Example (Germany)', licence: 'Apache-2.0', languages: `English and German ${mark}`, about: `Hears well. ${mark}`, bytes, here });
    const now = {
        server: true, silent: false, reported_at: new Date().toISOString(), result: null, asked: null, may_change: true,
        report: {
            models: [
                { file: `team/own${mark}.gguf`, bytes: 2.1e9, files: 1, sha256: 'f'.repeat(64), used_by: [], cluster: null },
                { file: 'used.gguf', bytes: 5.7e9, files: 1, sha256: 'e'.repeat(64), used_by: ['engine'], cluster: `office ${mark}` },
            ],
            catalogue: [offer('small', 'Small 4B', 2.7e9), offer('large', 'Large 200B', 120e9)],
            folder: '/srv/nettrades/models', free_bytes: 60e9, download: null,
            speech: {
                on: true, model: 'speech-old', file: 'speech-old/model.gguf',
                models: [speech('speech-old', 'Listens A', 1.0e9, true), speech('speech-new', 'Listens B', 2.5e9, false), speech('speech-huge', 'Listens C', 90e9, false)],
            },
        },
    };
    const found = [{ repo: `example/Found${mark}`, downloads: 12345, licence: `mit${mark}` }];
    const files = [{ file: `found-small${mark}.gguf`, bytes: 1.5e9, sha256: 'a'.repeat(64) }, { file: 'found-huge.gguf', bytes: 90e9, sha256: 'b'.repeat(64) }, { file: 'used.gguf', bytes: 5.7e9, sha256: 'e'.repeat(64) }];
    let order = null;
    let count = 0;
    function answer(method, body) {
        const sent = body ? JSON.parse(body) : null;
        if (method !== 'GET') asked.push([method, sent]);
        if (method === 'DELETE') now.asked = null;
        if (method === 'POST') {
            order = sent;
            now.asked = { what: sent.what, model: sent.model || null, words: sent.words || null, by: `Ada ${mark}`, at: now.reported_at };
        }
        return [now];
    }
    /** The server comes. progress: what the download is like then. */
    function come(progress) {
        const { report } = now;
        if (now.asked) {
            now.asked = null;
            now.result = { id: String(count += 1), what: order.what, model: order.model || null, ok: true };
            if (order.what === 'search') Object.assign(now.result, { words: order.words, found: order.words === 'nothing' ? [] : found });
            if (order.what === 'files') Object.assign(now.result, { licence: 'mit', files });
            if (order.what === 'get') report.download = { model: order.model, name: 'Small 4B', bytes: 0, size: 2.7e9, state: 'runs', code: null, detail: '', speed: null };
            if (order.what === 'speech') report.download = { model: order.model, name: 'Listens B', bytes: 0, size: 2.5e9, state: 'runs', code: null, detail: '', speed: null };
            if (order.what === 'pause') report.download.state = 'paused';
            if (order.what === 'go_on') report.download.state = 'runs';
            if (order.what === 'delete') report.models = report.models.filter((m) => m.file !== order.model);
        }
        if (progress === 'speaks') {
            Object.assign(report.speech, { model: report.download.model });
            report.speech.models.find((m) => m.id === report.speech.model).here = true;
            report.download = null;
        } else if (progress === 'done') {
            const { model } = report.download;
            const { file, bytes, sha256 } = report.catalogue.find((m) => m.id === model);
            report.models.push({ file, bytes, sha256, files: 1, used_by: [], cluster: null });
            report.download = null;
        } else if (progress) Object.assign(report.download, progress);
    }
    return { answer, asked, come, now };
};
