// =============================================================================
// FILE: launcher/test/mode-control.test.js
// PURPOSE:
//   Changing the operational mode from the Launcher (mode-control.js, in the
//   main process): it reads the mode itself, asks before a looser one, and
//   changes nothing when the answer is no or the mode is another by then.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { readMode, changeMode } = require('../mode-control');

const KEY = 'a-service-key-0123456789';
const PERSON = 'Zo%C3%AB%20%E6%9D%8E'; // Zoë 李, as a header holds it

/** A Coordinator and a NODE that remember what they were asked. */
function world({ key = KEY, mode = 'sovereign', connected = { marketplace: [], external: [] }, put, policy, answer = true } = {}) {
    const w = { mode, calls: [], asked: [], policies: [], logs: [] };
    const reply = (status, data) => ({ ok: status < 400, status, json: async () => data });
    const body = () => ({ mode: w.mode, name: 'x', changed_by: 'service:Ada', changed_by_name: 'Ada', changed_at: '2026-12-24T12:00:00+00:00', connected, secret: 'no' });
    w.deps = {
        coordinator: {
            baseUrl: 'http://coordinator:8000',
            apiKey: key,
            person: 'Zoë 李',
            fetch: async (url, init) => {
                w.calls.push({ url, method: init.method, key: init.headers['X-API-Key'], person: init.headers['X-NETTRADES-On-Behalf-Of'], body: init.body && JSON.parse(init.body) });
                if (init.method === 'GET') return reply(200, body());
                if (put) return put(reply);
                w.mode = JSON.parse(init.body).mode;
                return reply(200, body());
            },
        },
        node: {
            policyGet: async () => ({ success: true, data: policy || { operational_mode: 'sovereign', enrolled: false, api_formats: {}, local: {} } }),
            policySet: async (b) => { w.policies.push(b); return { success: true, data: {} }; },
        },
        ask: async (q) => { w.asked.push(q); return answer; },
        log: (line) => w.logs.push(line),
    };
    return w;
}

test('with a service key it shows the mode of the organisation', async () => {
    const w = world();
    const r = await readMode(w.deps);
    assert.deepStrictEqual(r, {
        success: true, scope: 'organisation',
        data: { mode: 'sovereign', changed_by: 'service:Ada', changed_by_name: 'Ada', changed_at: '2026-12-24T12:00:00+00:00', connected: { marketplace: [], external: [] } },
    });
    assert.deepStrictEqual(w.calls, [{ url: 'http://coordinator:8000/operational-mode', method: 'GET', key: KEY, person: PERSON, body: undefined }]);
});

test("without one it shows this computer's own", async () => {
    const w = world({ key: '' });
    const r = await readMode(w.deps);
    assert.strictEqual(r.scope, 'computer');
    assert.strictEqual(r.data.operational_mode, 'sovereign');
    assert.deepStrictEqual(w.calls, []);
});

test('a Coordinator that does not answer is said, never shown as a mode', async () => {
    const w = world();
    w.deps.coordinator.fetch = async () => { throw Object.assign(new Error('x'), { cause: { code: 'ECONNREFUSED' } }); };
    const r = await readMode(w.deps);
    assert.strictEqual(r.success, false);
    assert.strictEqual(r.scope, 'organisation');
    assert.match(r.error, /can't be reached \(ECONNREFUSED\)/);
    w.deps.coordinator.fetch = async () => ({ ok: false, status: 404, json: async () => ({ detail: 'Not Found' }) });
    assert.match((await readMode(w.deps)).error, /too old/);
});

test('a looser mode: asked first, then changed, naming the mode it was decided on and the person', async () => {
    const w = world();
    const r = await changeMode(w.deps, { scope: 'organisation', mode: 'hybrid' });
    assert.strictEqual(r.success, true, r.error);
    assert.strictEqual(r.data.mode, 'hybrid');
    assert.strictEqual(r.data.secret, undefined);
    assert.strictEqual(w.asked.length, 1);
    assert.strictEqual(w.asked[0].title, 'Switch to Hybrid Mode?');
    assert.deepStrictEqual(w.calls.at(-1), {
        url: 'http://coordinator:8000/operational-mode', method: 'PUT', key: KEY, person: PERSON,
        body: { mode: 'hybrid', previous_mode: 'sovereign' },
    });
    assert.ok(!w.logs.join().includes(KEY));
});

test('the answer no changes nothing', async () => {
    const w = world({ answer: false });
    const r = await changeMode(w.deps, { scope: 'organisation', mode: 'cloud' });
    assert.deepStrictEqual(r, { success: false, cancelled: true });
    assert.deepStrictEqual(w.calls.map((c) => c.method), ['GET']);
    const own = world({ answer: false });
    assert.strictEqual((await changeMode(own.deps, { scope: 'computer', mode: 'cloud' })).cancelled, true);
    assert.deepStrictEqual(own.policies, []);
});

test('a stricter mode is one click', async () => {
    const w = world({ mode: 'cloud' });
    assert.strictEqual((await changeMode(w.deps, { scope: 'organisation', mode: 'sovereign' })).success, true);
    assert.deepStrictEqual(w.asked, []);
    assert.strictEqual(w.mode, 'sovereign');
});

test('when someone else was faster, it says which mode is in force', async () => {
    const w = world({ put: (reply) => reply(409, { detail: { error: 'x', mode_in_force: 'cloud', name: 'Cloud' } }) });
    const r = await changeMode(w.deps, { scope: 'organisation', mode: 'hybrid' });
    assert.strictEqual(r.success, false);
    assert.match(r.error, /changed the mode in the meantime.*Cloud/);
    const broken = world({ put: (reply) => reply(503, { detail: { error: 'the operational mode change was not saved', mode_in_force: 'sovereign', name: '100% Sovereign AI' } }) });
    const b = await changeMode(broken.deps, { scope: 'organisation', mode: 'hybrid' });
    assert.match(b.error, /could not save it.*still 100% Sovereign AI/);
});

test('this computer: its own limit, or none when it follows its organisation', async () => {
    const w = world();
    assert.strictEqual((await changeMode(w.deps, { scope: 'computer', mode: 'cloud' })).success, true);
    assert.deepStrictEqual(w.policies, [{ operational_mode: 'cloud' }]);
    assert.strictEqual(w.asked.length, 1);

    const policy = { operational_mode: 'sovereign', enrolled: true, api_formats: {}, local: { operational_mode: 'sovereign' }, organisation: { operational_mode: 'hybrid', api_formats: {} } };
    const e = world({ policy });
    assert.strictEqual((await changeMode(e.deps, { scope: 'computer', mode: 'hybrid' })).success, true);
    assert.deepStrictEqual(e.policies, [{ operational_mode: null }]);
    const locked = world({ policy });
    const r = await changeMode(locked.deps, { scope: 'computer', mode: 'cloud' });
    assert.match(r.error, /Set by your organisation/);
    assert.deepStrictEqual([locked.asked, locked.policies], [[], []]);
});

test('what the page asks for is checked', async () => {
    for (const req of [null, {}, { scope: 'organisation', mode: 'turbo' }, { scope: 'everything', mode: 'cloud' }, { mode: 'cloud' }]) {
        const w = world();
        assert.strictEqual((await changeMode(w.deps, req)).success, false, JSON.stringify(req));
        assert.deepStrictEqual([w.calls, w.policies, w.asked], [[], [], []]);
    }
});
