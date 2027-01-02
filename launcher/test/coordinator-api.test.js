// =============================================================================
// FILE: launcher/test/coordinator-api.test.js
// PURPOSE:
//   The requests that the Launcher passes on from a panel to the Coordinator
//   (passOn in coordinator-api.js): only those on its list, with the service
//   key and the person's name, and the answer as the Coordinator gave it. That
//   the admin console has the same list is checked in
//   src/core/tests/test_ui_model_rules.py.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { passOn } = require('../coordinator-api');

const KEY = 'a-service-key-0123456789';
const WORKSPACE = 'wsp_01JZZZZZZZZZZZZZZZZZZZZZZZ';

function world({ status = 200, data = { version: 1 }, key = KEY } = {}) {
    const asked = [];
    const fetch = async (url, { method, headers, body }) => {
        asked.push({ method, url, key: headers['X-API-Key'], person: headers['X-NETTRADES-On-Behalf-Of'], body });
        return { ok: status < 400, status, json: async () => data };
    };
    return { asked, deps: { fetch, baseUrl: 'http://coordinator:8000', apiKey: key, person: 'Ada L.' } };
}

test("the panel's requests reach the Coordinator with the key and the person's name", async () => {
    const rule = { choice: 'fixed', models: ['acme-assistant@v3'] };
    for (const [method, path, body] of [
        ['GET', '/model-rules'],
        ['GET', '/model-rules/changes?limit=20'],
        ['PUT', '/model-rules/organisation?version=3&even_if_not_served=true', rule],
        ['DELETE', `/model-rules/${WORKSPACE}?version=4`],
        ['GET', '/router-policy'],
        ['PUT', '/router-policy', { auto_models: [] }],
        ['POST', '/inference/route-preview', { model: null }],
    ]) {
        const w = world();
        assert.deepStrictEqual(await passOn(w.deps, { method, path, body }), { ok: true, status: 200, data: { version: 1 } });
        assert.deepStrictEqual(w.asked, [{ method, url: `http://coordinator:8000${path}`, key: KEY, person: 'Ada%20L.', body: body && JSON.stringify(body) }]);
    }
});

test('nothing else is passed on', async () => {
    const w = world();
    for (const req of [
        undefined, {}, { method: 'GET' }, { method: 'GET', path: 7 }, { method: 'GET', path: 'http://[' },
        { method: 'DELETE', path: '/application-keys' },
        { method: 'DELETE', path: '/router-policy' },
        { method: 'POST', path: '/rpc-clusters/1/start' },
        { method: 'DELETE', path: '/rpc-clusters/one' },
        { method: 'POST', path: '/nodes' },
        { method: 'PUT', path: '/model-rules/everyone' },
        { method: 'GET', path: '/model-rules/../rpc-clusters/1/start' },
        { method: 'GET', path: '/model-rules/%2e%2e/nodes/enrol' },
        { method: 'GET', path: '//elsewhere.example/model-rules' },
        { method: 'GET', path: '/\\elsewhere.example/model-rules' },
        { method: 'GET', path: '@elsewhere.example/model-rules' },
        { method: 'GET', path: 'http://elsewhere.example/model-rules' },
    ]) {
        const r = await passOn(w.deps, req);
        assert.strictEqual(r.ok, false, JSON.stringify(req));
        assert.match(r.error, /does not pass this request on/, JSON.stringify(req));
    }
    assert.deepStrictEqual(w.asked, []);
});

test('only somebody who is signed in asks who they are, and a new key is in no log', async () => {
    const said = [];
    const real = { log: console.log, error: console.error, warn: console.warn };
    for (const name of Object.keys(real)) console[name] = (...what) => said.push(what.join(' '));
    try {
        const withKey = world();
        for (const path of ['/identity/me', '/my-connections', '/connected-changes', '/studio/workflows']) assert.match((await passOn(withKey.deps, { method: 'GET', path })).error, /^This belongs to a person\. Sign in to your organisation first/);
        assert.deepStrictEqual(withKey.asked, []);

        const w = world({ status: 201, data: { key: 'ntk_c_shown-once' } });
        const seen = [];
        const deps = { baseUrl: 'https://ai.example.org/api', session: { token: async () => 'the-token' }, fetch: (url, init) => { seen.push([init.method, url, init.headers.Authorization, init.headers['X-API-Key']]); return w.deps.fetch(url, init); } };
        await passOn(deps, { method: 'GET', path: '/identity/me' });
        const made = await passOn(deps, { method: 'POST', path: '/application-keys', body: { name: 'Editor' } });
        assert.strictEqual(made.data.key, 'ntk_c_shown-once');
        assert.deepStrictEqual(seen, [['GET', 'https://ai.example.org/api/identity/me', 'Bearer the-token', undefined], ['POST', 'https://ai.example.org/api/application-keys', 'Bearer the-token', undefined]]);
    } finally {
        Object.assign(console, real);
    }
    assert.deepStrictEqual(said, []);
});

test("the Coordinator's reason comes back whole, without the key", async () => {
    const data = { detail: { code: 'not_served', error: 'nothing serves x now' } };
    const w = world({ status: 409, data });
    const r = await passOn(w.deps, { method: 'PUT', path: '/model-rules/organisation', body: {} });
    assert.deepStrictEqual([r.ok, r.status, r.data], [false, 409, data]);
    assert.ok(!JSON.stringify(r).includes(KEY));
    const none = world({ key: '' });
    assert.match((await passOn(none.deps, { method: 'GET', path: '/model-rules' })).error, /You are not signed in to your organisation/);
    assert.deepStrictEqual(none.asked, []);
});

test('a request can name the workspace that it is about', async () => {
    const seen = [];
    const deps = { baseUrl: 'https://ai.example.org/api', session: { token: async () => 'the-token' }, fetch: async (url, { headers }) => { seen.push([url, headers['X-NETTRADES-Workspace']]); return { ok: true, status: 200, json: async () => ({}) }; } };
    await passOn(deps, { method: 'GET', path: '/studio/workflows?limit=5', workspace: WORKSPACE });
    await passOn(deps, { method: 'GET', path: '/studio/workflows' });
    // Only an id goes into the header.
    await passOn(deps, { method: 'GET', path: '/studio/workflows', workspace: `${WORKSPACE}\r\nX-API-Key: x` });
    const there = 'https://ai.example.org/api/studio/workflows';
    assert.deepStrictEqual(seen, [[`${there}?limit=5`, WORKSPACE], [there, undefined], [there, undefined]]);
    assert.strictEqual((await passOn(deps, { method: 'PUT', path: '/studio/assistants/ast_01JZZZZZZZZZZZZZZZZZZZZZZZ/offer' })).ok, false);
});
