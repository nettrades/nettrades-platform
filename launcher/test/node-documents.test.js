// =============================================================================
// FILE: launcher/test/node-documents.test.js
// PURPOSE:
//   Documents for the assistant (#647): choosing files in the window of the
//   operating system and what goes to the NODE (main/node-documents.js), the
//   file on its way (node-daemon.js), the sources of an answer (agent-view.js),
//   and a saved chat with them. test-e2e/documents.js looks at the screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const http = require('node:http');
const Module = require('node:module');
const os = require('node:os');
const path = require('node:path');
const { NodeClient } = require('../node-daemon');
const { chunkOf, requestOf, sourcesIn, sourceText, stepText, callText } = require('../agent-view');

const ID = 'a'.repeat(32);
const handlers = {};
const calls = [];
const now = { available: true, choose: [] };
const client = {
    documents: () => ({ success: true, data: { available: now.available, why: 'not here', kinds: ['.txt'], limits: { file_bytes: 2 * 2 ** 20 }, documents: [] } }),
    documentAdd: (name, file) => { calls.push(['add', name, file.toString()]); return name === 'bad.txt' ? { success: false, error: 'there is no text in it' } : { success: true }; },
    documentRead: (name, file) => { calls.push(['read', name, Buffer.isBuffer(file) && file.toString()]); return name === 'bad.bin' ? { success: false, status: 422, error: 'only text' } : { success: true, data: { parts: [{ page: 2, heading: 'Notice', text: 'Three months.' }, { text: 'End.' }] } }; },
    documentRemove: (id) => { calls.push(['remove', id]); return { success: true }; },
    meaningGet: (site) => { calls.push(['get', site]); return { success: true }; },
    meaningRemove: () => { calls.push(['forget']); return { success: true }; },
    documentPassage: (id, n) => { calls.push(['passage', id, n]); return { success: true }; },
};
const main = (name) => path.join(__dirname, '..', 'main', name);
let asked = null;
const stand = {
    electron: { dialog: { showOpenDialog: async (_, what) => { asked = what; return { canceled: !now.choose.length, filePaths: now.choose }; } } },
    [main('context.js')]: { registerSafe: (channel, handler) => { handlers[channel] = (...a) => handler({}, ...a); }, getWindow: () => null },
    [main('node.js')]: { nodeCall: async (f) => f(client), withNodeError: (r) => r },
};
const load = Module._load;
Module._load = (name, parent, ...rest) => stand[name.startsWith('.') ? `${path.resolve(path.dirname(parent.filename), name)}.js` : name] || load(name, parent, ...rest);
require('../main/node-documents');
Module._load = load;

test('only files that the person chose are added, and each that isn\'t says why', async (t) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-documents-'));
    t.after(() => fs.rmSync(dir, { recursive: true }));
    const file = (name, text) => { fs.writeFileSync(path.join(dir, name), text); return path.join(dir, name); };
    const add = handlers['node-documents-add'];
    assert.strictEqual((await add('/etc/passwd')).cancelled, true);
    assert.deepStrictEqual([calls, asked.filters[0].extensions], [[], ['txt']]);
    now.choose = [file('good.txt', 'Words'), file('bad.txt', ' '), file('large.txt', Buffer.alloc(2 * 2 ** 20 + 1)), path.join(dir, 'gone.txt')];
    const r = await add();
    assert.deepStrictEqual([r.success, r.added, r.failed.map((f) => f.name)], [true, 1, ['bad.txt', 'large.txt', 'gone.txt']]);
    assert.deepStrictEqual(r.failed.slice(0, 2).map((f) => f.why), ['there is no text in it', 'it is larger than 2 MB']);
    assert.deepStrictEqual(calls, [['add', 'good.txt', 'Words'], ['add', 'bad.txt', ' ']]);
    asked = null;
    now.available = false;
    assert.deepStrictEqual([await add(), asked], [{ success: false, error: 'not here' }, null]);
});

test('only a document and a passage go to the NODE', async () => {
    calls.length = 0;
    for (const a of [['remove', '../keys'], ['remove'], ['passage', ID, '1'], ['passage', ID, 0], ['passage', 'x', 1]]) assert.strictEqual((await handlers[`node-document-${a[0]}`](...a.slice(1))).success, false);
    assert.deepStrictEqual(calls, []);
    await handlers['node-document-remove'](ID);
    await handlers['node-document-passage'](ID, 2);
    assert.deepStrictEqual(calls, [['remove', ID], ['passage', ID, 2]]);
});

test('a file for one question is read by the NODE (#296)', async () => {
    calls.length = 0;
    const read = handlers['node-file-text'];
    const bytes = new TextEncoder().encode('abc');
    for (const wrong of [[], ['a.txt'], ['', bytes], ['a.txt', '/etc/passwd'], [{}, bytes]]) assert.deepStrictEqual(await read(...wrong), { success: false, error: 'this is not a file' });
    assert.deepStrictEqual(calls, []);
    const first = async (name) => (await read(name, bytes)).text.split('\n')[0];
    assert.deepStrictEqual([await first('a.PDF'), await first('a.pptx'), await first('a.docx')], ['[Page 2: Notice]', '[Slide 2: Notice]', '[Notice]']);
    assert.strictEqual((await read('a.docx', bytes.buffer)).text, '[Notice]\nThree months.\n\nEnd.');
    assert.deepStrictEqual(calls[0], ['read', 'a.PDF', 'abc']);
    assert.deepStrictEqual(await read('bad.bin', bytes), { success: false, status: 422, error: 'only text' });
});

test('the model that finds by meaning comes from a site that the NODE knows', async () => {
    calls.length = 0;
    for (const site of [undefined, 'https://example.org', '__proto__']) assert.strictEqual((await handlers['node-meaning-get'](site)).success, false);
    assert.deepStrictEqual(calls, []);
    await handlers['node-meaning-get']('modelscope');
    await handlers['node-meaning-remove']();
    assert.deepStrictEqual(calls, [['get', 'modelscope'], ['forget']]);
});

test('a file arrives as it is', async (t) => {
    let got = null;
    const server = http.createServer((req, res) => {
        const parts = [];
        req.on('data', (c) => parts.push(c));
        req.on('end', () => { got = [req.method, req.url, req.headers['content-type'], Buffer.concat(parts)]; res.writeHead(201).end('{}'); });
    });
    await new Promise((r) => { server.listen(0, '127.0.0.1', r); });
    t.after(() => server.close());
    const file = Buffer.from([0x50, 0x4b, 0, 0xff, 0xfe]);
    await new NodeClient(`127.0.0.1:${server.address().port}`, 'a'.repeat(64)).documentAdd('Verträge & more?.docx', file);
    assert.deepStrictEqual(got, ['POST', '/v1/documents?name=Vertr%C3%A4ge%20%26%20more%3F.docx', 'application/octet-stream', file]);
});

test('the sources of an answer', () => {
    assert.deepStrictEqual(requestOf({ messages: [] }, { files: true, documents: true, programs: ['a'] }).tools.map((t) => t.server_label), ['nettrades', 'documents', 'a']);
    const source = (number, more) => ({ number, document: ID, name: 'lease.docx', passage: 4, heading: 'Notice', ...more });
    const { step } = chunkOf({ type: 'response.output_item.done', item: { type: 'mcp_call', server_label: 'documents', name: 'search_documents', arguments: '{"query":"notice"}', status: 'completed',
        output: 'SECRET', nettrades: { sources: [source(1), source(2, { page: 3 }), source('3'), source(4, { passage: 0 }), null] } } });
    assert.ok(!JSON.stringify(step).includes('SECRET'), 'what a document says stays in the main process');
    assert.deepStrictEqual(step.sources.map((s) => s.number), [1, 2]);
    assert.strictEqual(stepText(step), '📚 Searched your documents for “notice”');
    assert.strictEqual(sourceText(step.sources[1]), '[2] lease.docx, page 3, Notice');
    const numbers = (content, steps = [step]) => { const r = sourcesIn(content, steps); return [r.cited, r.sources.map((s) => s.number)]; };
    assert.deepStrictEqual(numbers('Three months [2].'), [true, [2]]);
    assert.deepStrictEqual(numbers('Three months [2, 1] and [9].'), [true, [1, 2]]);
    assert.deepStrictEqual(numbers('Three months.'), [false, [1, 2]]);
    assert.deepStrictEqual(numbers('a [1]', [{ tool: 'read_file' }]), [false, []]);
    assert.strictEqual(sourcesIn('x', undefined).sources.length, 0);
    assert.strictEqual(callText({ caller: 'launcher', tool: 'search_documents', decision: 'allowed' }), 'the chat searched your documents');
});
