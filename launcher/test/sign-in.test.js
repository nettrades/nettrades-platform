// =============================================================================
// FILE: launcher/test/sign-in.test.js
// PURPOSE:
//   Signing in to the Coordinator (launcher/sign-in.js, #377) against a
//   stand-in for the Coordinator and its Keycloak, over real HTTP. That a
//   real Keycloak accepts it is checked in
//   src/core/tests/test_keycloak_integration.py.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { signIn, Session, CLIENT } = require('../sign-in');
const { call, leads } = require('../coordinator-api');

const s256 = (text) => crypto.createHash('sha256').update(text).digest('base64url');
const refused = (error) => [400, { error }];

/** A Coordinator and its Keycloak. w.change alters what they answer. */
async function world(fn, change = {}) {
    const w = { change, asked: [], refresh: new Set(), access: '', count: 0, question: null, revoked: [], roles: ['admin'], known: true };
    const tokens = (nonce) => {
        w.refresh.clear(); // each can be used once
        const refresh = `refresh-${++w.count}`;
        w.refresh.add(refresh);
        w.access = `access-${w.count}`;
        const claims = { iss: w.issuer, aud: CLIENT, nonce, ...change.claims };
        return { access_token: w.access, refresh_token: refresh, expires_in: 300, id_token: `x.${Buffer.from(JSON.stringify(claims)).toString('base64url')}.x` };
    };
    const answers = {
        '/api/.well-known/oauth-protected-resource': () => change.about || { resource: `${w.web}/api`, authorization_servers: [w.issuer] },
        '/realms/nettrades/.well-known/openid-configuration': () => ({
            issuer: w.issuer, authorization_response_iss_parameter_supported: true,
            authorization_endpoint: `${w.issuer}/auth`, token_endpoint: `${w.issuer}/token`, revocation_endpoint: `${w.issuer}/revoke`, ...change.metadata,
        }),
        '/realms/nettrades/token': (form) => {
            if (change.down) return [502, {}];
            if (form.get('client_id') !== CLIENT) return refused('invalid_client');
            if (form.get('grant_type') === 'refresh_token') return w.refresh.has(form.get('refresh_token')) ? tokens() : refused('invalid_grant');
            const q = w.question;
            const good = form.get('code') === 'the-code' && form.get('redirect_uri') === q.get('redirect_uri') && s256(form.get('code_verifier')) === q.get('code_challenge');
            return good ? tokens(q.get('nonce')) : refused('invalid_grant');
        },
        '/realms/nettrades/revoke': (form) => { w.revoked.push(form.get('token')); w.refresh.delete(form.get('token')); return {}; },
        '/api/identity/me': (_form, req) => {
            if (req.headers.authorization !== `Bearer ${w.access}`) return [401, {}];
            return w.known ? { principal_id: 'prn_1', display_name: 'Ada', email: 'ada@example.org', roles: w.roles, ...w.who } : [403, w.why ? { detail: w.why } : {}];
        },
        '/api/keys': (form) => (w.recent ? JSON.parse([...form.keys()][0]) : [401, { detail: "Confirm that it's you" }, { 'WWW-Authenticate': 'Bearer error="insufficient_user_authentication", max_age="900"' }]),
        '/api/nodes': (_form, req) => (req.headers.authorization === `Bearer ${w.access}` ? { nodes: [] } : [401, {}]),
    };
    const server = http.createServer((req, res) => {
        let body = '';
        req.on('data', (c) => { body += c; });
        req.on('end', () => {
            const at = new URL(req.url, w.web).pathname;
            w.asked.push(at);
            const answer = answers[at] ? answers[at](new URLSearchParams(body), req) : [404, {}];
            const [status, data, more] = Array.isArray(answer) ? answer : [200, answer];
            res.writeHead(status, { 'Content-Type': 'application/json', ...more });
            res.end(JSON.stringify(data));
        });
    });
    await new Promise((r) => { server.listen(0, '127.0.0.1', r); });
    w.web = `http://127.0.0.1:${server.address().port}`;
    w.issuer = `${w.web}/realms/nettrades`;
    try { await fn(w); } finally { server.closeAllConnections(); await new Promise((r) => { server.close(r); }); }
}

/** What the browser brings back. more: changes to it, null leaves a value out. */
async function back(w, more = {}) {
    const url = new URL(w.question.get('redirect_uri'));
    for (const [k, v] of Object.entries({ code: 'the-code', state: w.question.get('state'), iss: w.issuer, ...more })) if (v !== null) url.searchParams.set(k, v);
    const r = await fetch(url);
    return { status: r.status, text: await r.text() };
}

/** Signs in, as main/sign-in.js does. browser(): what the person does there. */
function enter(w, browser = () => back(w), more = {}) {
    w.kept = [];
    w.over = [];
    return signIn({
        fetch, web: w.web, keep: (...what) => w.kept.push(what), ended: (why) => w.over.push(why),
        open: (url) => { w.opened = new URL(url); w.question = w.opened.searchParams; w.browser = Promise.resolve(browser()); w.browser.catch(() => {}); },
        ...more,
    });
}

test('a person signs in with PKCE in their browser, and the Coordinator says who they are', async () => {
    await world(async (w) => {
        const s = await enter(w);
        assert.deepStrictEqual(s.person, { id: 'prn_1', name: 'Ada', email: 'ada@example.org', roles: ['admin'] });
        assert.strictEqual(s.leads, true);
        const q = Object.fromEntries(w.question);
        assert.strictEqual(w.opened.pathname, '/realms/nettrades/auth');
        assert.deepStrictEqual([q.client_id, q.response_type, q.code_challenge_method, q.scope], ['nettrades-launcher', 'code', 'S256', 'openid email profile offline_access']);
        assert.match(q.redirect_uri, /^http:\/\/127\.0\.0\.1:\d+\/callback$/);
        for (const name of ['state', 'nonce', 'code_challenge']) assert.match(q[name], /^[\w-]{43}$/, name);
        assert.ok(!('prompt' in q) && !('client_secret' in q));
        assert.strictEqual((await w.browser).status, 200);
        assert.deepStrictEqual(w.kept, [['refresh-1', s.person]], 'kept once it is known who it is');
        assert.strictEqual(await s.token(), 'access-1');
        await assert.rejects(back(w), 'the port is closed');
    });
});

test("what isn't this sign-in's answer is refused, and the wait goes on", async () => {
    await world(async (w) => {
        const seen = [];
        const s = await enter(w, async () => {
            for (const more of [{ state: 'another' }, { state: null }, { iss: 'https://elsewhere.example' }, { iss: null }]) seen.push((await back(w, more)).status);
            seen.push((await fetch(new URL('/', w.question.get('redirect_uri')))).status);
            seen.push((await fetch(w.question.get('redirect_uri'), { method: 'POST' })).status);
            const [first, second] = await Promise.allSettled([back(w), back(w)]);
            seen.push([first, second].filter((r) => r.status === 'fulfilled' && r.value.status === 200).length);
        });
        await w.browser;
        assert.deepStrictEqual(seen, [400, 400, 400, 400, 404, 404, 1]);
        assert.strictEqual(s.person.name, 'Ada');
        assert.strictEqual(w.asked.filter((p) => p.endsWith('/token')).length, 1);
    });
});

test('it ends when the person cancels, there or here, or does nothing', async () => {
    await world(async (w) => {
        await assert.rejects(enter(w, () => back(w, { code: null, error: 'access_denied' })), /cancelled in the browser/);
        await assert.rejects(enter(w, () => back(w, { error: 'server_error' })), /refused it/);
        await assert.rejects(enter(w, () => {}, { waitMs: 60 }), /nobody signed in/);
        const ac = new AbortController();
        await assert.rejects(enter(w, () => ac.abort(), { signal: ac.signal }), /cancelled/);
        assert.ok(!w.asked.some((p) => p.endsWith('/token')) && !w.kept.length);
    });
});

test('it says so when the person has to pass the sign-in of their organisation', async () => {
    await world(async (w) => {
        w.known = false;
        for (const why of ['Use the sign-in of your organisation', 'Sign in again: your organisation asks for it every 24 hours', 'Your request to join waits for an administrator']) {
            w.why = why;
            await assert.rejects(enter(w), (e) => e.message === why[0].toLowerCase() + why.slice(1));
        }
        assert.deepStrictEqual(w.kept, []);
    });
});

test('nothing is kept of somebody whom the Coordinator does not know, or of a wrong answer', async () => {
    await world(async (w) => {
        w.known = false;
        await assert.rejects(enter(w), /not invited to this Coordinator/);
        assert.deepStrictEqual([w.kept, w.revoked], [[], ['refresh-1']]);
        w.known = true;
        for (const claims of [{ nonce: 'other' }, { aud: 'nettrades-ui' }, { iss: 'https://elsewhere.example' }]) {
            w.change.claims = claims;
            await assert.rejects(enter(w), /belongs to another sign-in/);
            assert.deepStrictEqual(w.kept, []);
        }
        assert.strictEqual(w.revoked.length, 4);
    });
});

test('nobody is sent to a place that is not safe', async () => {
    const at = 'https://id.example.org/realms/nettrades';
    for (const [change, why] of [
        [{ about: { resource: 'https://other.example/api', authorization_servers: [at] } }, /calls itself https:\/\/other\.example\. Use that address/],
        [{ metadata: { issuer: 'https://other.example' } }, /describes itself wrongly/],
        [{ metadata: { token_endpoint: 'https://other.example/token' } }, /describes itself wrongly/],
        [{ metadata: { revocation_endpoint: undefined } }, /describes itself wrongly/]]) {
        await world(async (w) => {
            await assert.rejects(enter(w), why);
            assert.strictEqual(w.opened, undefined);
        }, change);
    }
    await world(async (w) => {
        for (const issuer of ['http://id.example.org/realms/nettrades', 'file:///x', undefined]) {
            w.change.about = { resource: `${w.web}/api`, authorization_servers: issuer && [issuer] };
            await assert.rejects(enter(w), /not a safe one/);
        }
    });
});

test('the token is renewed before it ends, by one request, and the new one is kept first', async () => {
    await world(async (w) => {
        let time = 0;
        const s = await enter(w, undefined, { now: () => time });
        time = 250_000;
        assert.strictEqual(await s.token(), 'access-1');
        time = 256_000;
        w.roles = ['member'];
        assert.deepStrictEqual(await Promise.all([s.token(), s.token(), s.token()]), Array(3).fill('access-2'));
        assert.strictEqual(w.kept.at(-1)[0], 'refresh-2');
        assert.strictEqual(s.leads, false, 'a role that was taken away counts');
        // A later start goes on from what was kept.
        const [refresh, person] = w.kept.at(-1);
        const later = new Session({ fetch, place: s.place, refresh, person });
        assert.strictEqual(later.person.name, 'Ada');
        assert.strictEqual(await later.token(), 'access-3');
    });
});

test('a Keycloak that is away ends nothing; a refusal does, once', async () => {
    await world(async (w) => {
        const s = await enter(w);
        w.change.down = true;
        await assert.rejects(s.token(true), /HTTP 502/);
        assert.deepStrictEqual(w.over, []);
        w.change.down = false;
        assert.strictEqual(await s.token(true), 'access-2');
        w.refresh.clear();
        await assert.rejects(s.token(true), /has ended/);
        await assert.rejects(s.token(), /signed out/);
        assert.deepStrictEqual(w.over, ['your sign-in has ended. Sign in again']);
    });
});

test('signing out revokes the token, and the next time the password is asked for', async () => {
    await world(async (w) => {
        const s = await enter(w);
        assert.strictEqual(await s.signOut(), true);
        assert.deepStrictEqual(w.revoked, ['refresh-1']);
        await assert.rejects(s.token(), /signed out/);
        await enter(w, undefined, { askAgain: true });
        assert.strictEqual(w.question.get('prompt'), 'login');
    });
});

test('a person confirms that it is them: the same session goes on with new tokens', async () => {
    await world(async (w) => {
        const s = await enter(w);
        const browser = (more) => ({ open: (url) => { w.question = new URL(url).searchParams; back(w, more); } });
        // Not confirmed: the session stays as it was.
        await assert.rejects(s.again(browser({ code: null, error: 'access_denied' })), /cancelled in the browser/);
        assert.strictEqual(await s.token(), 'access-1');

        const { person } = s;
        await s.again(browser());
        assert.deepStrictEqual([w.question.get('prompt'), w.question.get('login_hint')], ['login', 'ada@example.org']);
        assert.strictEqual(await s.token(), 'access-2');
        assert.deepStrictEqual(w.kept.at(-1), ['refresh-2', person], 'the next start needs the new one');
        assert.deepStrictEqual([w.revoked, w.over], [[], []]);

        // Somebody else, who is known here too, is not this person.
        w.who = { principal_id: 'prn_2', display_name: 'Bo' };
        await assert.rejects(s.again(browser()), /that is the account of Bo/);
        assert.deepStrictEqual([s.person.name, await s.token(), w.kept.length], ['Ada', 'access-2', 2]);
        assert.deepStrictEqual(w.revoked, ['refresh-3']);
    });
});

test('a step that needs a recent sign-in asks once and is sent again as it was', async () => {
    await world(async (w) => {
        const session = await enter(w);
        let asked = 0;
        const deps = { fetch, baseUrl: session.base, session };
        const confirm = async () => { asked += 1; w.recent = true; return true; };
        const no = await call({ ...deps, confirm: async () => false }, 'POST', '/keys', { name: 'laptop' });
        assert.deepStrictEqual([no.ok, no.status, no.error], [false, 401, "Confirm that it's you"]);
        assert.strictEqual(w.count, 1, 'a new token would not help');
        const yes = await call({ ...deps, confirm }, 'POST', '/keys', { name: 'laptop' });
        assert.deepStrictEqual([yes.ok, yes.data, asked], [true, { name: 'laptop' }, 1]);
        // It is not asked a second time when that didn't help.
        const never = async () => { asked += 1; return true; };
        w.recent = false;
        assert.strictEqual((await call({ ...deps, confirm: never }, 'POST', '/keys', {})).status, 401);
        assert.strictEqual(asked, 2);
    });
});

test('the Coordinator is asked as this person; a refused token is renewed once', async () => {
    await world(async (w) => {
        const session = await enter(w);
        const deps = { fetch, baseUrl: session.base, session, apiKey: 'never-sent' };
        assert.deepStrictEqual(await call(deps, 'GET', '/nodes'), { ok: true, status: 200, data: { nodes: [] } });
        assert.strictEqual(leads(deps), true);
        w.access = 'ended-early';
        assert.strictEqual((await call(deps, 'GET', '/nodes')).ok, true);
        assert.strictEqual(w.count, 2);
        w.refresh.clear();
        w.access = 'ended-early';
        assert.deepStrictEqual(await call(deps, 'GET', '/nodes'), { ok: false, error: 'Your sign-in has ended. Sign in again.' });
    });
});

test('no token goes to the page, to the log or into a file as it is', () => {
    const main = fs.readFileSync(path.join(__dirname, '..', 'main', 'sign-in.js'), 'utf8');
    for (const line of main.split('\n').filter((l) => /log(Info|Error)\(|send\(|return \{|changeConfig\(/.test(l))) assert.doesNotMatch(line, /\brefresh\b|token|_access/, line);
    assert.match(main, /safeStorage\.encryptString\(refresh\)/);
    assert.match(main, /\['basic_text', 'unknown'\]\.includes\(safeStorage\.getSelectedStorageBackend\(\)\)/);
});
