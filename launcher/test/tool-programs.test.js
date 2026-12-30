// =============================================================================
// FILE: launcher/test/tool-programs.test.js
// PURPOSE:
//   Programs with tools (#646): what is read from a command or a block that
//   the person pasted, what they see before one starts, and the way to the
//   NODE (main/node-programs.js, with a stand-in for the NODE and the window
//   of the operating system). test-e2e/programs.js looks at the screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const Module = require('node:module');
const { read, startText, stateOf, usable } = require('../tool-programs');

const one = (text) => { const r = read(text); assert.ok(r.programs, r.error); assert.strictEqual(r.programs.length, 1); return r.programs[0]; };

test('a command', () => {
    assert.deepStrictEqual(one('npx -y @somebody/server-notes@1.2.3 /home/me/notes'), { name: 'server-notes', command: 'npx', args: ['-y', '@somebody/server-notes@1.2.3', '/home/me/notes'], settings: {} });
    assert.deepStrictEqual(one('"C:\\Program Files\\Notes\\Notes Server.exe" --folder "D:\\My notes" \'\''), { name: 'notes-server', command: 'C:\\Program Files\\Notes\\Notes Server.exe', args: ['--folder', 'D:\\My notes', ''], settings: {} });
    assert.deepStrictEqual(one('TOKEN=a=b /opt/tools/calendar.py'), { name: 'calendar', command: '/opt/tools/calendar.py', args: [], settings: { TOKEN: 'a=b' } });
    assert.strictEqual(one('nettrades').name, 'program', 'the name of the NODE\'s own tools is taken');
});

test('a block of JSON, whole or its inner lines', () => {
    const inner = '"My Notes": { "command": "notes", "args": ["--all"], "env": { "TOKEN": "x" } }';
    const notes = { name: 'my-notes', command: 'notes', args: ['--all'], settings: { TOKEN: 'x' } };
    for (const text of [`{"mcpServers": {${inner}}}`, `"mcpServers": {${inner}},`, `{"servers": {${inner}}}`, `{${inner}}`, inner]) assert.deepStrictEqual(one(text), notes, text);
    assert.strictEqual(one('{"command": "/opt/notes"}').name, 'notes');
    assert.deepStrictEqual(read(`{"mcpServers": {${inner}, "b": {"command": "b"}}}`).programs.map((p) => p.name), ['my-notes', 'b']);
});

test('what can\'t be read says why', () => {
    for (const [text, why] of [['', /nothing is there/], ['a "b', /never closed/], ['A=1', /no command/], ['a\nb', /one line/], ['{"mcpServers": {"a": {"command": "a"}', /brackets/], ['{"mcpServers": {}}', /no program/],
        ['{"mcpServers": {"far": {"url": "https://example.org"}}}', /on another computer/], ['{"a": {"args": []}}', /has no command/], ['{"a": {"command": "a", "args": "b"}}', /args/], ['{"a": {"command": "a", "env": {"b": 1}}}', /env/]]) {
        assert.match(read(text).error || '', why, text);
    }
});

const program = (more) => ({ name: 'notes', command: 'npx', program: '/usr/bin/npx', args: ['-y', 'notes@1'], settings: ['TOKEN'], elsewhere: ['notes@1'], state: 'program', digest: 'd1', on: true, tools: [], ...more });

test('before it starts, the person sees all of it', () => {
    const t = startText(program({ args: ['-y', 'notes@1', 'a\u202eb\nc'] }));
    assert.match(t.message, /“notes”/);
    for (const part of ['File: /usr/bin/npx', 'Argument 1: -y', 'Argument 2: notes@1', 'Argument 3: a⟦U+202E⟧b⟦U+000A⟧c', 'Settings: TOKEN', '“notes@1”: no file here has this name']) assert.ok(t.detail.includes(part), part);
    assert.ok(!startText(program({ elsewhere: undefined })).detail.includes('internet'));
    assert.strictEqual(startText(program({ args: ['x'.repeat(2000)] })), null, 'never a part of it only');
    assert.strictEqual(startText(program({ args: Array(30).fill('x') })), null);
});

test('how it is', () => {
    const tool = (use, more) => ({ name: 't', use, ...more });
    for (const [p, word, what] of [[{}, 'Waits for you', /has never run/], [{ why: 'the program was changed since you approved it' }, 'Waits for you', /^The program was changed .* allow it again/],
        [{ state: 'tools', tools: [tool('')] }, 'Waits for you', /These are its tools/], [{ state: 'tools', tools: [tool('', { changed: true })] }, 'Waits for you', /aren't what you approved/],
        [{ state: 'broken', why: 'it stopped' }, 'Doesn\'t work', /it stopped/], [{ state: 'forbidden', why: 'no' }, 'Not allowed', /no/], [{ state: 'off' }, 'Off', /^$/], [{ state: 'ready' }, 'Ready', /^$/], [{ state: 'new' }, 'new', /^$/]]) {
        const [w, , text] = stateOf(program(p));
        assert.strictEqual(w, word);
        assert.match(text, what);
    }
    assert.deepStrictEqual([['ready', 'ask'], ['ready', 'always'], ['ready', 'off'], ['tools', 'ask'], ['off', 'ask']].map(([state, use]) => usable({ state, tools: [tool(use)] })), [true, true, false, false, false]);
});

// ─── The main process ────────────────────────────────────────────────────────

const handlers = {};
const calls = [];
const shown = [];
const now = { servers: [], press: 1 };
const client = new Proxy({}, { get: (_, name) => (...a) => { calls.push([name, ...a]); return { success: true, data: name === 'programs' ? { servers: now.servers } : {} }; } });
const main = (name) => path.join(__dirname, '..', 'main', name);
const stand = {
    electron: { dialog: { showMessageBox: async (_, what) => { shown.push(what); return { response: now.press }; } } },
    [main('context.js')]: { registerSafe: (channel, handler) => { handlers[channel] = (...a) => handler({}, ...a); }, getWindow: () => null, logInfo: () => {} },
    [main('node.js')]: { nodeCall: async (f) => f(client), withNodeError: (r) => r },
};
const load = Module._load;
Module._load = (name, parent, ...rest) => stand[name.startsWith('.') ? `${path.resolve(path.dirname(parent.filename), name)}.js` : name] || load(name, parent, ...rest);
require('../main/node-programs');
Module._load = load;

test('a program starts only after a yes in the window of the operating system', async () => {
    const approve = handlers['node-program-approve'];
    now.servers = [program()];
    now.press = 0;
    assert.deepStrictEqual(await approve('notes', 'd1'), { success: true, cancelled: true });
    assert.deepStrictEqual([shown[0].defaultId, shown[0].cancelId, shown[0].buttons[0]], [0, 0, 'Don\'t allow']);
    assert.ok(shown[0].detail.includes('/usr/bin/npx'));
    assert.deepStrictEqual(calls, [['programs']]);

    now.press = 1;
    await approve('notes', 'd1');
    assert.deepStrictEqual(calls.at(-1), ['programApprove', 'notes', 'd1']);

    // Another digest, another name, and one that can't be shown: no window and no start.
    calls.length = shown.length = 0;
    for (const [name, digest] of [['notes', 'd2'], ['other', 'd1'], ['notes', ''], ['notes'], ['../x', 'd1']]) assert.strictEqual((await approve(name, digest)).success, false);
    now.servers = [program({ args: ['x'.repeat(3000)] })];
    assert.match((await approve('notes', 'd1')).error, /too long/);
    assert.deepStrictEqual([shown.length, calls.filter(([name]) => name !== 'programs').length], [0, 0]);
});

test('its tools are approved on the page', async () => {
    calls.length = shown.length = 0;
    now.servers = [program({ state: 'tools', digest: 't1' })];
    await handlers['node-program-approve']('notes', 't1');
    assert.deepStrictEqual([shown.length, calls.at(-1)], [0, ['programApprove', 'notes', 't1']]);
});

test('only what is known goes to the NODE', async () => {
    calls.length = 0;
    for (const [channel, ...a] of [['put', 'Notes', {}], ['put', 'notes', null], ['remove', 'a/b'], ['check', ''], ['use', 'notes', 'on'], ['use', 'nettrades', {}]]) assert.strictEqual((await handlers[`node-program-${channel}`](...a)).success, false, channel);
    assert.deepStrictEqual(calls, []);
    await handlers['node-program-put']('notes', { command: 'c', args: [], settings: { A: 'b' }, more: 1 });
    await handlers['node-program-use']('notes', { on: false, more: 1 });
    await handlers['node-program-check']('notes');
    await handlers['node-program-remove']('notes');
    assert.deepStrictEqual(calls, [['programPut', 'notes', { command: 'c', args: [], settings: { A: 'b' } }], ['programUse', 'notes', { on: false, tools: undefined }], ['programCheck', 'notes'], ['programRemove', 'notes']]);
});
