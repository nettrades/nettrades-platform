// =============================================================================
// FILE: launcher/test/agent-view.test.js
// PURPOSE:
//   A chat that may look into the person's folders (#645): the request that
//   goes to the NODE, its events as a chat answer (agent-view.js with
//   chat-stream.js, over a real connection), and the words for the person.
//   test-e2e/chat-files.js looks at the screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const { NodeClient } = require('../node-daemon');
const { finish } = require('../chat-view');
const { stepText, endText, callText, chunkOf, requestOf } = require('../agent-view');

const call = (name, args, status = 'completed') => ({ type: 'response.output_item.done', output_index: 0, item: { type: 'mcp_call', name, arguments: JSON.stringify(args), status, output: 'SECRET TEXT OF THE FILE' } });
const text = (delta) => ({ type: 'response.output_text.delta', output_index: 1, delta });
const message = { type: 'response.output_item.added', item: { type: 'message' } };

/** Asks a NODE that answers with these events. */
async function ask(events, { cut = false, use = { files: true } } = {}) {
    const seen = [];
    const server = http.createServer((req, res) => {
        let body = '';
        req.on('data', (c) => { body += c; });
        req.on('end', () => {
            seen.push({ url: req.url, body: JSON.parse(body) });
            res.writeHead(200, { 'Content-Type': 'text/event-stream' });
            for (const e of events) res.write(`event: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`);
            if (cut) res.socket.destroy(); else res.end();
        });
    });
    await new Promise((r) => { server.listen(0, '127.0.0.1', r); });
    const steps = [];
    let shown = '';
    try {
        const client = new NodeClient(`127.0.0.1:${server.address().port}`, 'a'.repeat(64), { chatTimeoutMs: 3000 });
        const r = await client.agentStream({ model: 'm.gguf', messages: [{ role: 'user', content: 'Hi' }], temperature: 0.2 }, use, { onStep: (s) => steps.push(s), onText: (t) => { shown += t; } });
        return { r, steps, shown, asked: seen[0] };
    } finally {
        server.closeAllConnections();
        await new Promise((r) => { server.close(r); });
    }
}

test('the request, the steps and the answer', async () => {
    const { r, steps, shown, asked } = await ask([
        { type: 'response.created', response: {} }, { type: 'response.reasoning_text.delta', delta: 'Hm.' }, message, text('Let me look.'),
        call('search_files', { text: 'budget' }), call('read_file', { path: 'work/none.txt' }, 'failed'), message, text('It is '), text('10.'),
        { type: 'response.completed', response: { status: 'completed' } }]);
    assert.strictEqual(asked.url, '/v1/responses');
    assert.deepStrictEqual(asked.body, { model: 'm.gguf', temperature: 0.2, input: [{ role: 'user', content: 'Hi' }], tools: [{ type: 'mcp', server_label: 'nettrades' }], stream: true });
    assert.deepStrictEqual([r.success, r.content, r.reasoning, r.finishReason], [true, 'Let me look.\n\nIt is 10.', 'Hm.', 'stop']);
    assert.strictEqual(shown, r.content);
    assert.deepStrictEqual(steps, [{ tool: 'search_files', path: '', text: 'budget', ok: true }, { tool: 'read_file', path: 'work/none.txt', text: '', ok: false }]);
    assert.ok(!JSON.stringify([r, steps]).includes('SECRET'), 'what a file says stays in the main process');
});

test('programs with tools', async () => {
    const theirs = (more) => { const e = call('add', { text: 'SECRET' }); Object.assign(e.item, { server_label: 'notes' }, more); return e; };
    const list = (label, error) => ({ type: 'response.output_item.done', item: { type: 'mcp_list_tools', server_label: label, tools: [], error } });
    const { r, steps, asked } = await ask([list('notes', null), list('old', 'it is turned off'), theirs(), theirs({ status: 'failed' }), message, text('Done.'), { type: 'response.completed', response: {} }], { use: { files: false, programs: ['notes', 'old'] } });
    assert.deepStrictEqual(asked.body.tools, [{ type: 'mcp', server_label: 'notes' }, { type: 'mcp', server_label: 'old' }]);
    assert.strictEqual(r.content, 'Done.');
    assert.deepStrictEqual(steps.map(stepText), ['🔧 old can\'t be used: it is turned off', '🔧 Used notes: add', '🔧 Tried notes: add, without success']);
    assert.ok(!JSON.stringify([r, steps]).includes('SECRET'));
    for (const [decision, words] of [['allowed', 'used notes: add'], ['approved', 'used, you allowed it: notes: add'], ['refused: the person said no to this; x', 'wanted to use, you didn\'t allow it: notes: add'], ['refused: it is turned off', 'wanted to use, not done: notes: add']]) {
        assert.strictEqual(callText({ caller: 'launcher', tool: 'notes/add', decision }), `the chat ${words}`);
    }
});

test('a run that ended early says why', async () => {
    for (const [reason, words] of [['max_tool_calls', /as many things/], ['max_time', /ten minutes/], ['max_context', /more than this model can hold/], ['max_output_tokens', /cut off here/]]) {
        const { r } = await ask([message, text('Some.'), { type: 'response.incomplete', response: { incomplete_details: { reason } } }]);
        assert.match(finish({ content: '', reasoning: '' }, r).note, words, reason);
        const { r: none } = await ask([{ type: 'response.incomplete', response: { incomplete_details: { reason } } }]);
        assert.ok(finish({ content: '', reasoning: '' }, none).note, reason);
    }
});

test('an error, and a connection that breaks', async () => {
    const { r } = await ask([{ type: 'response.failed', response: { error: { message: 'no folder is chosen any more' } } }]);
    assert.deepStrictEqual([r.success, r.error], [false, 'no folder is chosen any more']);
    assert.strictEqual((await ask([message, text('Some')], { cut: true })).r.success, false);
    assert.strictEqual((await ask([message, text('Some')])).r.success, false, 'an answer without an end broke off');
});

test('in words', () => {
    const step = (tool, more) => stepText({ tool, path: '', text: '', ok: true, ...more });
    assert.strictEqual(step('list_files', { path: '.' }), '📁 Looked at your folders');
    assert.strictEqual(step('list_files', { path: '/work/' }), '📁 Looked into work');
    assert.strictEqual(step('read_file', { path: 'work/a.txt' }), '📄 Read work/a.txt');
    assert.strictEqual(step('read_file', { path: 'work/a.txt', ok: false }), '📄 Read work/a.txt: not possible');
    assert.strictEqual(step('search_files', { text: 'x', path: 'work' }), '🔎 Searched for “x” in work');
    assert.strictEqual(endText('stop'), '');
    assert.strictEqual(callText({ caller: 'launcher', tool: 'read_file', decision: 'allowed' }), 'the chat read a file');
    assert.strictEqual(callText({ caller: 'a1', tool: 'search_files', decision: 'refused: x' }), 'another program searched (not allowed)');
    assert.strictEqual(step('write_file', { path: 'work/a.txt' }), '✏️ Wrote work/a.txt');
    assert.strictEqual(step('write_file', { path: 'work/a.txt', ok: false }), '✏️ work/a.txt wasn\'t changed');
    for (const [decision, words] of [['approved', 'changed a file: you allowed it'], ['refused: the person said no to this change; x', 'wanted to change a file: you didn\'t allow it'],
        ['refused: the person didn\'t answer in time', 'wanted to change a file: nothing was changed'], ['approved, but not possible any more', 'wanted to change a file: nothing was changed']]) {
        assert.strictEqual(callText({ caller: 'launcher', tool: 'write_file', decision }), `the chat ${words}`);
    }
    const odd = chunkOf({ type: 'response.output_item.done', item: { type: 'mcp_call', name: 5, arguments: 'x'.repeat(9), status: 'failed' } });
    assert.deepStrictEqual(odd.step, { tool: '', path: '', text: '', ok: false });
});

test('what was asked of the systems of the organisation', () => {
    const step = (more) => stepText({ organisation: true, tool: 'Leads', systems: [], ok: false, ...more });
    assert.strictEqual(step({ ok: true, systems: ['A', 'B'] }), '🏢 Asked A, B: Leads');
    assert.strictEqual(step({ ok: true, systems: ['A'], why: 'no answer from B' }), '🏢 Asked A: Leads (no answer from B)');
    assert.strictEqual(step({ why: 'no answer from B' }), '🏢 Leads: no answer from B');
    assert.strictEqual(step({ tool: '', why: 'none is connected for you' }), '🏢 Your organisation\'s systems can\'t be used: none is connected for you');
});

test('code that the model ran', () => {
    // What the person wants the model to be told goes with the NODE's own words.
    const question = { role: 'user', content: 'Hi' };
    const { instructions, input } = requestOf({ messages: [{ role: 'system', content: 'Be short.' }, question] }, { code: true });
    assert.deepStrictEqual([instructions, input], ['Be short.', [question]]);
    assert.ok(!('instructions' in requestOf({ messages: [question] }, { code: true })));
    assert.deepStrictEqual(requestOf({ messages: [] }, { code: true }).tools, [{ type: 'mcp', server_label: 'code' }]);
    const done = (status, code) => chunkOf({ type: 'response.output_item.done', item: { type: 'mcp_call', server_label: 'code', name: 'run_python', arguments: JSON.stringify({ code }), status, output: 'SECRET' } }).step;
    assert.deepStrictEqual(done('completed', 'print(1)'), { tool: 'run_python', path: '', text: '', ok: true, code: 'print(1)' });
    assert.strictEqual(done('completed', 7).code, '');
    assert.strictEqual(done('completed', 'x'.repeat(30000)).code.length, 20000);
    assert.strictEqual(stepText(done('completed', 'a')), '🧮 Ran code');
    assert.strictEqual(stepText(done('failed', 'a')), '🧮 Ran code, which failed');
    assert.strictEqual(callText({ caller: 'launcher', tool: 'run_python', decision: 'allowed' }), 'the chat ran code in the sandbox');
});
