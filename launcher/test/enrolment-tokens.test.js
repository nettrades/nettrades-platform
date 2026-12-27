'use strict';
// The Tokens tab makes Coordinator enrolment tokens (#337). The calls are
// made in the main process with the service key; the page never receives
// the key, the token is never in an IPC argument or a log line, and a saved
// token file is new and private (0600).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const et = require('../enrolment-tokens');

const KEY = 'service-key-must-never-reach-the-page-0123456789';
const TOKEN = 'Abcdefghijklmnopqrstuvwxyz0123456789_-ABCDE';
const JOIN = `nte2.${TOKEN}.${'M'.repeat(400)}`;
const PIN = `sha256:${'ab'.repeat(32)}`;

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

// A fake Coordinator: records each request, answers from `answers`.
function coordinator(answers) {
    const seen = [];
    const fetch = async (url, init) => {
        seen.push({ url, init });
        const a = answers[`${init.method} ${new URL(url).pathname}`];
        if (a instanceof Error) throw a;
        const { status = 200, body = {} } = a || { status: 404, body: { detail: 'Not Found' } };
        return { ok: status < 400, status, json: async () => body };
    };
    return { fetch, seen };
}

function deps(answers, extra = {}) {
    const c = coordinator(answers);
    const logged = [];
    return {
        c,
        logged,
        d: {
            fetch: c.fetch, baseUrl: 'http://127.0.0.1:8000', apiKey: KEY,
            vault: new et.TokenVault(), logf: (l) => logged.push(l), ...extra,
        },
    };
}

test('a token is made with the service key, in the main process', async () => {
    const { c, d } = deps({
        'POST /nodes/enrolment-tokens': {
            status: 201,
            body: { id: 7, role: 'rpc_worker', token: TOKEN, join_token: JOIN, ca_pin: PIN, expires_at: '2026-12-25T10:00:00+00:00' },
        },
    });
    const r = await et.createToken(d, { role: 'rpc_worker', ttlSeconds: 3600 });
    assert.strictEqual(r.success, true);
    assert.deepStrictEqual(
        { id: r.id, role: r.role, kind: r.kind, token: r.token, ca_pin: r.ca_pin },
        { id: 7, role: 'rpc_worker', kind: 'join', token: JOIN, ca_pin: PIN },
    );
    const [req] = c.seen;
    assert.strictEqual(req.url, 'http://127.0.0.1:8000/nodes/enrolment-tokens');
    assert.strictEqual(req.init.headers['X-API-Key'], KEY);
    assert.deepStrictEqual(JSON.parse(req.init.body), { role: 'rpc_worker', ttl_seconds: 3600 });
});

test('without the NODE TLS address the plain token is returned and marked so', async () => {
    const { d } = deps({ 'POST /nodes/enrolment-tokens': { status: 201, body: { id: 8, role: 'rpc_worker', token: TOKEN, expires_at: 'x' } } });
    const r = await et.createToken(d, {});
    assert.strictEqual(r.kind, 'plain');
    assert.strictEqual(r.token, TOKEN);
    assert.strictEqual(r.ca_pin, null);
});

test('the page never receives the service key, even in errors', async () => {
    const answers = {
        'POST /nodes/enrolment-tokens': { status: 201, body: { id: 7, role: 'rpc_worker', token: TOKEN, join_token: JOIN, expires_at: 'x' } },
        'GET /nodes/enrolment-tokens': { status: 200, body: { tokens: [{ id: 7, role: 'rpc_worker', state: 'open', secret: KEY }] } },
        'POST /nodes/enrolment-tokens/7/revoke': { status: 200, body: { status: 'revoked', id: 7 } },
    };
    const { d } = deps(answers);
    const results = [
        await et.createToken(d, {}),
        await et.listTokens(d, {}),
        await et.revokeToken(d, 7),
    ];
    // A failing Coordinator, and one that can't be reached.
    const refused = deps({
        'GET /nodes/enrolment-tokens': { status: 401, body: { detail: 'Missing or invalid API key' } },
        'POST /nodes/enrolment-tokens': Object.assign(new Error(`fetch failed ${KEY}`), { cause: { code: 'ECONNREFUSED' } }),
    });
    results.push(await et.listTokens(refused.d, {}));
    results.push(await et.createToken(refused.d, {}));
    for (const r of results) assert.ok(!JSON.stringify(r).includes(KEY), JSON.stringify(r));
    assert.match(results[3].error, /invalid API key/);
    assert.match(results[4].error, /can't be reached \(ECONNREFUSED\)/);
});

test('a listed token has only the known fields, never the token', async () => {
    const { d } = deps({
        'GET /nodes/enrolment-tokens': {
            body: { tokens: [{ id: 3, role: 'rpc_worker', state: 'used', used_by_node_key: 'nd-0123456789abcdef', token_hash: 'h', token: TOKEN }, { id: 'x' }] },
        },
    });
    const r = await et.listTokens(d, { includeClosed: true });
    assert.strictEqual(r.success, true);
    assert.strictEqual(r.tokens.length, 1); // the one without a valid id is dropped
    assert.deepStrictEqual(Object.keys(r.tokens[0]).sort(), [...et.LISTED_FIELDS].sort());
    assert.ok(!JSON.stringify(r).includes(TOKEN));
    assert.ok(!JSON.stringify(r).includes('token_hash'));
});

test('include_closed is asked for only when wanted', async () => {
    const { c, d } = deps({ 'GET /nodes/enrolment-tokens': { body: { tokens: [] } } });
    await et.listTokens(d, {});
    await et.listTokens(d, { includeClosed: true });
    assert.deepStrictEqual(c.seen.map((s) => s.url), [
        'http://127.0.0.1:8000/nodes/enrolment-tokens',
        'http://127.0.0.1:8000/nodes/enrolment-tokens?include_closed=true',
    ]);
});

test('only the known roles and expiries are sent', async () => {
    const { c, d } = deps({});
    for (const bad of [{ role: 'admin' }, { role: '__proto__' }, { ttlSeconds: 60 }, { ttlSeconds: 30 * 24 * 3600 }, { ttlSeconds: '3600; drop' }]) {
        const r = await et.createToken(d, bad);
        assert.strictEqual(r.success, false, JSON.stringify(bad));
    }
    assert.strictEqual(c.seen.length, 0);
    assert.deepStrictEqual(et.validateCreate({ role: 'inference_server', ttlSeconds: 604800 }), { role: 'inference_server', ttl_seconds: 604800 });
});

test('an answer that is not a token is refused', async () => {
    const { d } = deps({ 'POST /nodes/enrolment-tokens': { status: 201, body: { id: 7, token: 'short' } } });
    const r = await et.createToken(d, {});
    assert.strictEqual(r.success, false);
    assert.strictEqual(d.vault.size(), 0);
});

test('the token is never logged', async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-tok-'));
    const { d, logged } = deps({
        'POST /nodes/enrolment-tokens': { status: 201, body: { id: 7, role: 'rpc_worker', token: TOKEN, join_token: JOIN, expires_at: 'x' } },
        'POST /nodes/enrolment-tokens/7/revoke': { body: { status: 'revoked', id: 7 } },
    }, { fs });
    await et.createToken(d, {});
    et.saveTokenFile(d, 7, path.join(dir, 'join-token'));
    await et.revokeToken(d, 7);
    assert.ok(logged.length >= 3);
    for (const l of logged) {
        assert.ok(!l.includes(TOKEN) && !l.includes(KEY), l);
    }
    fs.rmSync(dir, { recursive: true, force: true });
});

test('Save to file writes a new private file, by id, and forgets the token', async (t) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-tok-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const { d } = deps({ 'POST /nodes/enrolment-tokens': { status: 201, body: { id: 7, role: 'rpc_worker', token: TOKEN, join_token: JOIN, expires_at: 'x' } } }, { fs });
    await et.createToken(d, {});
    const file = path.join(dir, 'join-token');
    const old = process.umask(0);
    try {
        assert.deepStrictEqual(et.saveTokenFile(d, 7, file), { success: true });
    } finally {
        process.umask(old);
    }
    assert.strictEqual(fs.readFileSync(file, 'utf8'), `${JOIN}\n`);
    if (process.platform !== 'win32') assert.strictEqual(fs.statSync(file).mode & 0o777, 0o600);
    // Saved once: the token is no longer kept.
    assert.strictEqual(d.vault.get(7), null);
    assert.strictEqual(et.saveTokenFile(d, 7, path.join(dir, 'again')).success, false);
});

test('Save to file never overwrites a file', async (t) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-tok-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const file = path.join(dir, 'precious');
    fs.writeFileSync(file, 'keep me');
    const { d } = deps({ 'POST /nodes/enrolment-tokens': { status: 201, body: { id: 7, role: 'rpc_worker', token: TOKEN, join_token: JOIN, expires_at: 'x' } } }, { fs });
    await et.createToken(d, {});
    const r = et.saveTokenFile(d, 7, file);
    assert.strictEqual(r.success, false);
    assert.match(r.error, /exists already/);
    assert.strictEqual(fs.readFileSync(file, 'utf8'), 'keep me');
    assert.strictEqual(d.vault.get(7), JOIN); // still there to save elsewhere
});

test('the vault forgets a token after a few minutes', () => {
    let now = 1000;
    const v = new et.TokenVault({ now: () => now, keepMs: 500 });
    v.put(1, 'a');
    assert.strictEqual(v.get(1), 'a');
    now += 501;
    assert.strictEqual(v.get(1), null);
    assert.strictEqual(v.size(), 0);
});

test('revoking: by id, a closed token says why, and the token is forgotten', async () => {
    const { c, d } = deps({
        'POST /nodes/enrolment-tokens': { status: 201, body: { id: 7, role: 'rpc_worker', token: TOKEN, join_token: JOIN, expires_at: 'x' } },
        'POST /nodes/enrolment-tokens/7/revoke': { status: 404, body: { detail: 'No open enrolment token with this id' } },
    });
    await et.createToken(d, {});
    const r = await et.revokeToken(d, 7);
    assert.strictEqual(r.success, false);
    assert.match(r.error, /no longer open/);
    assert.strictEqual(d.vault.get(7), null);
    for (const bad of [0, -1, 1.5, '7/../x', 'abc', null, {}]) {
        assert.strictEqual((await et.revokeToken(d, bad)).success, false);
    }
    assert.strictEqual(c.seen.length, 2); // create, and the one valid revoke
});

// ---- main.js and preload.js wiring -----------------------------------------
function handlerBody(src, channel) {
    const start = src.indexOf(`registerSafe('${channel}'`);
    assert.ok(start >= 0, `main.js registers ${channel}`);
    const next = src.indexOf('\nregisterSafe(', start + 1);
    return src.slice(start, next < 0 ? undefined : next);
}

test('main.js serves the Tokens tab from the Coordinator', () => {
    const main = require('./page-source').mainSource();
    assert.ok(!main.includes('gpu.registration.token'), 'the earlier registration tokens are gone');
    for (const ch of ['list-tokens', 'create-token', 'revoke-token', 'save-enrolment-token', 'forget-enrolment-token']) {
        const body = handlerBody(main, ch);
        assert.match(body, /enrolmentTokens\.|enrolmentTokenDeps\(|tokenVault\./, `${ch} uses enrolment-tokens.js`);
    }
    // The file is chosen in the main process; the page sends only the id.
    assert.match(handlerBody(main, 'save-enrolment-token'), /dialog\.showSaveDialog/);
});

test('the page sends only ids and choices, never a token', () => {
    const page = require('./page-source').pageSource();
    const calls = [...page.matchAll(/ask\('(listTokens|createToken|revokeToken|saveEnrolmentToken|forgetEnrolmentToken)'(.*?)\);/g)].map((m) => `${m[1]}${m[2]}`).sort();
    assert.deepStrictEqual(calls, ['createToken, { role: role.value, ttlSeconds: Number(ttl.value) }', 'forgetEnrolmentToken, id', 'forgetEnrolmentToken, r.id',
        'listTokens, { includeClosed: closedTokens }', 'revokeToken, id', 'saveEnrolmentToken, id']);
});

test('the module ships with the Launcher', () => {
    const pkg = JSON.parse(read('package.json'));
    assert.ok(pkg.build.files.includes('enrolment-tokens.js'));
});
