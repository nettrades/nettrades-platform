// =============================================================================
// FILE: launcher/test/questions.test.js
// PURPOSE:
//   The changes that wait for a yes or no (#645), on their way from the NODE
//   to the page and back: main/question-loop.js, main/node-questions.js and
//   main/node-agent.js with a stand-in for the NODE's program.
//   test-e2e/questions.js looks at the screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const Module = require('node:module');
const { watchQuestions } = require('../main/question-loop');

const answer = (version, ...questions) => ({ success: true, status: 200, data: { version, questions } });
/** Runs the loop on these answers of the NODE, until there are none left. */
async function watched(answers, more = {}) {
    const asked = [];
    const shown = [];
    let waits = 0;
    await watchQuestions({ ask: async (after) => { asked.push(after); return answers.shift(); }, show: (q) => shown.push(q), alive: () => answers.length > 0,
        wait: async () => { waits++; }, ...more });
    return { asked, shown, waits };
}

test('news is shown once, and the next request says what is known', async () => {
    const r = await watched([answer(7), answer(8, 'a'), answer(8, 'a'), answer(9), answer(9)]);
    assert.deepStrictEqual(r.asked, [0, 7, 8, 8, 9]);
    assert.deepStrictEqual(r.shown, [[], ['a'], [], []]);
    assert.strictEqual(r.waits, 0);
});

test('a NODE that fails is asked again later; its questions go away meanwhile', async () => {
    const r = await watched([answer(8, 'a'), { success: false, error: 'x' }, { success: false, status: 500 }, answer(8, 'a'), answer(8, 'a')]);
    assert.deepStrictEqual(r.asked, [0, 8, 0, 0, 8]);
    assert.deepStrictEqual(r.shown, [['a'], [], ['a'], []]);
    assert.strictEqual(r.waits, 2);
});

test('an older NODE is asked once', async () => {
    for (const status of [404, 501, 503]) assert.deepStrictEqual((await watched([{ success: false, status }, answer(1)])).asked, [0]);
});

test('without a window the NODE isn\'t asked, so it knows that nobody is here', async () => {
    let looks = 0;
    const r = await watched([answer(1), answer(2)], { here: () => ++looks > 3 });
    assert.deepStrictEqual([r.waits, r.asked], [3, [0, 1]]);
});

// ─── The main process ────────────────────────────────────────────────────────

const handlers = {};
const sent = [];
const calls = [];
const messages = [];
const window = { focused: false, flashes: 0, isFocused() { return this.focused; }, flashFrame() { this.flashes++; }, isDestroyed: () => false, isMinimized: () => false, show() {}, focus() { this.focused = true; } };
class Notification {
    constructor(what) { messages.push(this); this.what = what; }
    static isSupported() { return true; }
    on(name, f) { this[name] = f; }
    show() {}
    close() { this.closed = true; }
}
const node = { answers: [], state: null, started: null };
const client = { questions: (after) => { calls.push(['questions', after]); return node.answers.shift(); }, questionAnswer: (...a) => { calls.push(['answer', ...a]); return { success: true, status: 204 }; },
    agentState: () => node.state, agentFolders: (...a) => { calls.push(['folders', ...a]); return node.state; } };
const main = (name) => path.join(__dirname, '..', 'main', name);
const stand = {
    electron: { Notification, dialog: {} },
    [main('context.js')]: { registerSafe: (channel, handler) => { handlers[channel] = handler; }, getWindow: () => window, send: (...a) => sent.push(a), logInfo: () => {} },
    [main('node.js')]: { nodeCall: async (f) => f(client), withNodeError: (r) => r, onDaemon: (f) => { node.started = f; } },
};
const load = Module._load;
Module._load = (name, parent, ...rest) => {
    const file = name.startsWith('.') ? `${path.resolve(path.dirname(parent.filename), name)}.js` : name;
    return stand[file] || load(name, parent, ...rest);
};
const { askPerson } = require('../main/node-questions');
require('../main/node-agent');
Module._load = load;

test('the page gets the questions, and somebody who looks elsewhere a message', async () => {
    const question = { id: 'a'.repeat(32), path: 'work/secret-name.txt', after: 'secret text' };
    node.answers = [answer(1), answer(2, question), answer(3, question), answer(4)];
    node.started(() => node.answers.length > 0);
    while (node.answers.length) await new Promise(setImmediate);
    await new Promise(setImmediate);
    assert.deepStrictEqual(sent.map(([channel, all]) => [channel, all.length]), [['node-questions', 0], ['node-questions', 1], ['node-questions', 1], ['node-questions', 0]]);
    assert.strictEqual(messages.length, 1, 'one message for one question');
    assert.strictEqual(window.flashes, 1);
    assert.ok(!JSON.stringify(messages[0].what).includes('secret'), 'the message doesn\'t say what is in the file');
    assert.ok(messages[0].closed);
    assert.deepStrictEqual(handlers['node-questions'](), { success: true, questions: [] });
});

test('a question of the Launcher itself stands among those of the NODE, and never goes to it', async () => {
    const [stop, soon] = [new AbortController(), (ms) => new Date(Date.now() + ms).toISOString()];
    const of = (until, signal = stop.signal) => askPerson({ kind: 'change', until, system: 'secret-system' }, signal);
    const waiting = () => handlers['node-questions']().questions;
    calls.length = messages.length = 0;
    window.focused = false;
    const asked = [of(soon(60_000)), of(soon(60_000)), of(soon(30)), of(soon(60_000))];
    assert.strictEqual(waiting().length, 4);
    assert.match(messages[0].what.body, /in a system of your organisation/);
    assert.ok(!JSON.stringify(messages[0].what).includes('secret'));
    const [yes, no] = waiting().map((q) => q.id);
    assert.strictEqual((await handlers['node-question-answer']({}, yes, 'yes')).success, false);
    for (const [id, allow] of [[yes, true], [no, false]]) assert.ok((await handlers['node-question-answer']({}, id, allow)).success);
    assert.deepStrictEqual(await Promise.all(asked.slice(0, 3)), [true, false, false], 'no answer in time is a no');
    stop.abort();
    assert.strictEqual(await asked[3], false);
    assert.deepStrictEqual([waiting(), calls], [[], []]);
    assert.strictEqual(await of(soon(60_000)), false, 'after Stop nobody is asked');
});

test('an answer goes to the NODE only when it is one', async () => {
    calls.length = 0;
    for (const bad of [['x', true], [`../${'a'.repeat(29)}`, true], ['a'.repeat(32), 'yes'], ['a'.repeat(32)], [5, true]]) {
        assert.strictEqual((await handlers['node-question-answer']({}, ...bad)).success, false);
    }
    assert.deepStrictEqual(calls, []);
    assert.ok((await handlers['node-question-answer']({}, 'a'.repeat(32), false)).success);
    assert.deepStrictEqual(calls, [['answer', 'a'.repeat(32), false]]);
});

test('changes are allowed for one folder at a time, and only for a chosen one', async () => {
    calls.length = 0;
    node.state = { success: true, data: { folders: [{ path: '/a', changes: true }, { path: '/b', changes: false }] } };
    const set = handlers['node-agent-changes'];
    assert.strictEqual((await set({}, '/c', true)).success, false);
    assert.strictEqual((await set({}, '/a', 'no')).success, false);
    await set({}, '/b', true);
    await set({}, '/a', false);
    assert.deepStrictEqual(calls, [['folders', ['/a', '/b'], ['/a', '/b']], ['folders', ['/a', '/b'], []]]);
    await handlers['node-agent-remove']({}, '/a');
    assert.deepStrictEqual(calls.at(-1), ['folders', ['/b'], undefined], 'the others stay as they are');
});
