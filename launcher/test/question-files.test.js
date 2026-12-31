// =============================================================================
// FILE: launcher/test/question-files.test.js
// PURPOSE:
//   Reading a document that goes with a question (question-files.js, #620).
//   coordinator-chat.test.js has the questions, test-e2e/chat-attachments.js
//   the screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const { read } = require('../question-files');

const BYTES = new Uint8Array([37, 80, 68, 70]).buffer; // as the page sends it
const PDF = 'application/pdf';

/** Reads a document with a Coordinator that answers like this. */
async function reading(status, answer, name = 'a&b.pdf', bytes = BYTES) {
    const seen = [];
    const fetch = async (url, options) => { seen.push([url, options]); return { ok: status === 200, status, headers: new Headers(), json: async () => answer }; };
    return [await read({ fetch, baseUrl: 'https://c/api', apiKey: 'k' }, name, bytes), seen];
}

test('the document goes to the reader as it is, and its text says where something is', async () => {
    const [r, [[url, { method, headers, body }]]] = await reading(200, { media_type: PDF, cut: true, without_text: [2, 3], parts: [
        { page: 1, heading: 'Costs', text: 'ten' }, { page: 4, heading: '', text: 'eleven' }, { page: null, heading: '', text: 'end' }] });
    assert.deepStrictEqual([url, method, headers['Content-Type'], [...body]], ['https://c/api/documents/read?name=a%26b.pdf', 'POST', 'application/octet-stream', [37, 80, 68, 70]]);
    assert.deepStrictEqual(r, { success: true, text: '[Page 1: Costs]\nten\n\n[Page 4]\neleven\n\nend', note: 'no text on page 2, 3; it is too long: the end is missing' });
});

test('slides are called slides, and a text document has no pages', async () => {
    const parts = [{ page: 2, heading: '', text: 'x' }];
    assert.strictEqual((await reading(200, { media_type: 'application/vnd.openxmlformats-officedocument.presentationml.presentation', parts }))[0].text, '[Slide 2]\nx');
    assert.strictEqual((await reading(200, { media_type: 'application/vnd.oasis.opendocument.text', parts }))[0].text, 'x');
});

test('without text, or when the Coordinator refuses it, the reason is said', async () => {
    assert.match((await reading(200, { media_type: PDF, parts: [], without_text: [1] }))[0].error, /Is it a scan/);
    assert.deepStrictEqual((await reading(413, { detail: 'the file is larger than 50 MB' }))[0], { success: false, status: 413, error: 'the file is larger than 50 MB' });
    for (const [name, bytes] of [['', BYTES], ['a.pdf', '/etc/passwd'], [null, null]]) {
        const [r, seen] = await reading(200, {}, name, bytes);
        assert.deepStrictEqual([r.success, seen.length], [false, 0]);
    }
});
