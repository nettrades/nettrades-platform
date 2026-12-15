'use strict';
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { EventEmitter } = require('node:events');
const nd = require('../node-daemon');

// ---- binary location ----
test('daemonBinary prefers env override, then packaged resources, then the dev build', () => {
    const exists = (set) => (p) => set.includes(p);
    const dev = path.join('/repo/launcher', '..', 'nettrades-netsvc', 'nettrades-netsvc');
    const pkg = path.join('/res', 'node', 'nettrades-netsvc');
    assert.strictEqual(nd.daemonBinary({ platform: 'linux', env: { NETTRADES_NODE_BIN: '/x/bin' }, resourcesPath: '/res', dirname: '/repo/launcher', exists: exists(['/x/bin', pkg, dev]) }), '/x/bin');
    assert.strictEqual(nd.daemonBinary({ platform: 'linux', env: {}, resourcesPath: '/res', dirname: '/repo/launcher', exists: exists([pkg, dev]) }), pkg);
    assert.strictEqual(nd.daemonBinary({ platform: 'linux', env: {}, resourcesPath: undefined, dirname: '/repo/launcher', exists: exists([dev]) }), dev);
    assert.strictEqual(nd.daemonBinary({ platform: 'linux', env: {}, resourcesPath: undefined, dirname: '/repo/launcher', exists: () => false }), null);
    assert.match(nd.daemonBinary({ platform: 'win32', env: {}, resourcesPath: 'C:\\res', dirname: 'C:\\repo', exists: () => true }), /nettrades-netsvc\.exe$/);
});

// ---- keychain token ----
test('macOS reads the Keychain with an argument array', () => {
    const calls = [];
    const tok = nd.readToken({ platform: 'darwin', env: {}, home: '/h', run: (c, a) => { calls.push([c, a]); return 'tok123\n'; } });
    assert.strictEqual(tok, 'tok123');
    assert.deepStrictEqual(calls[0], ['security', ['find-generic-password', '-s', 'ai.nettrades.node', '-a', 'daemon-api-token', '-w']]);
});

test('Linux reads Secret Service via secret-tool', () => {
    const calls = [];
    const tok = nd.readToken({ platform: 'linux', env: {}, home: '/h', run: (c, a) => { calls.push([c, a]); return 'abc'; } });
    assert.strictEqual(tok, 'abc');
    assert.deepStrictEqual(calls[0], ['secret-tool', ['lookup', 'service', 'ai.nettrades.node', 'account', 'daemon-api-token']]);
});

test('Windows decrypts the DPAPI blob; the path is passed in the environment, not the script', () => {
    let seen;
    const tok = nd.readToken({
        platform: 'win32', env: { LOCALAPPDATA: 'C:\\Users\\a b\\AppData\\Local', PATH: 'p' }, home: 'C:\\Users\\a',
        run: (c, a, o) => { seen = { c, a, o }; return 'wintok'; },
    });
    assert.strictEqual(tok, 'wintok');
    assert.strictEqual(seen.c, 'powershell.exe');
    assert.ok(Array.isArray(seen.a) && seen.a.includes('-NoProfile'));
    assert.ok(seen.o.env.NT_DPAPI_FILE.endsWith('node-token.dpapi'));
    assert.ok(!seen.a.join(' ').includes('a b'), 'user path must not be interpolated into the script');
    assert.ok(seen.a.join(' ').includes('Unprotect'));
});

test('falls back to the 0600 token file when no keychain answers', () => {
    const fail = () => { throw new Error('no secret service'); };
    const tok = nd.readToken({ platform: 'linux', env: { XDG_CONFIG_HOME: '/cfg' }, home: '/h', run: fail, readFile: (p) => { assert.strictEqual(p, path.join('/cfg', 'NETTRADES', 'node-token')); return 'filetok\n'; } });
    assert.strictEqual(tok, 'filetok');
});

test('Windows service-mode token file under ProgramData is a fallback', () => {
    const fail = () => { throw new Error('x'); };
    const tok = nd.readToken({ platform: 'win32', env: { LOCALAPPDATA: 'C:\\L', PROGRAMDATA: 'C:\\PD' }, home: 'h', run: fail, readFile: (p) => { assert.match(p, /NETTRADES.*node.*token$/); return 'svc'; } });
    assert.strictEqual(tok, 'svc');
});

test('no token anywhere is an error, never an empty string', () => {
    const fail = () => { throw new Error('x'); };
    assert.throws(() => nd.readToken({ platform: 'linux', env: {}, home: '/h', run: fail, readFile: fail }), /token not found/);
    assert.throws(() => nd.readToken({ platform: 'linux', env: {}, home: '/h', run: () => '  \n', readFile: () => '' }), /token not found/);
});

// ---- HTTP client ----
function fakeDaemon(handler) {
    return new Promise((resolve) => {
        const srv = http.createServer(handler);
        srv.listen(0, '127.0.0.1', () => resolve({ srv, addr: '127.0.0.1:' + srv.address().port }));
    });
}

test('NodeClient sends the bearer token on /v1 routes and none on /health', async () => {
    const seen = [];
    const { srv, addr } = await fakeDaemon((req, res) => {
        let b = ''; req.on('data', (c) => { b += c; });
        req.on('end', () => { seen.push({ m: req.method, u: req.url, a: req.headers.authorization, b }); res.setHeader('content-type', 'application/json'); res.end('{"ok":true}'); });
    });
    try {
        const c = new nd.NodeClient(addr, 'T');
        await c.health(); await c.gpus(); await c.models();
        await c.download('https://h/x.gguf', 'x.gguf', 'ab'); await c.downloadStatus('j 1'); await c.shutdown();
        assert.strictEqual(seen[0].a, undefined);
        assert.strictEqual(seen[1].a, 'Bearer T');
        assert.deepStrictEqual(seen.map((s) => s.m + ' ' + s.u), [
            'GET /health', 'GET /v1/gpus', 'GET /v1/models', 'POST /v1/models/download', 'GET /v1/models/download/j%201', 'POST /v1/shutdown']);
        assert.deepStrictEqual(JSON.parse(seen[3].b), { url: 'https://h/x.gguf', filename: 'x.gguf', sha256: 'ab' });
    } finally { srv.close(); }
});

test('the client refuses a non-loopback daemon address', async () => {
    await assert.rejects(() => nd.request('192.168.1.5:47800', 'GET', '/health'), /non-loopback/);
    await assert.rejects(() => nd.request('example.com:80', 'GET', '/health'), /non-loopback/);
});

test('waitHealthy retries until the daemon answers, and times out otherwise', async () => {
    let n = 0;
    const { srv, addr } = await fakeDaemon((req, res) => { n++; res.statusCode = n < 3 ? 503 : 200; res.end('{"status":"ok"}'); });
    try {
        const j = await nd.waitHealthy(addr, { timeoutMs: 5000, intervalMs: 10 });
        assert.strictEqual(j.status, 'ok');
        assert.ok(n >= 3);
    } finally { srv.close(); }
    await assert.rejects(() => nd.waitHealthy('127.0.0.1:1', { timeoutMs: 150, intervalMs: 20 }), /did not become healthy/);
});

// ---- spawn ----
function fakeSpawn() {
    const calls = [];
    const spawn = (bin, args, opts) => {
        const child = new EventEmitter();
        child.stdout = new EventEmitter(); child.stderr = new EventEmitter();
        child.kill = () => { child.killed = true; };
        calls.push({ bin, args, opts, child });
        return child;
    };
    return { spawn, calls };
}

test('startDaemon spawns with an argument array, no shell, and resolves on the listening line', async () => {
    const { spawn, calls } = fakeSpawn();
    const logs = [];
    const p = nd.startDaemon({ bin: '/opt/nettrades-netsvc', addr: '127.0.0.1:0', extraArgs: ['--data-dir', '/d d'], spawn, onLog: (l) => logs.push(l) });
    const { child, args, opts } = calls[0];
    assert.deepStrictEqual(args, ['run', '--addr', '127.0.0.1:0', '--data-dir', '/d d']);
    assert.ok(!opts.shell, 'must not use a shell');
    child.stdout.emit('data', Buffer.from('starting up\n{"event":"listening","addr":"127.0.0.1:5555","token_backend":"secret-service"}\n'));
    const r = await p;
    assert.strictEqual(r.addr, '127.0.0.1:5555');
    assert.strictEqual(r.tokenBackend, 'secret-service');
    assert.deepStrictEqual(logs, ['starting up']);
});

test('startDaemon handles a listening line split across chunks', async () => {
    const { spawn, calls } = fakeSpawn();
    const p = nd.startDaemon({ bin: '/b', spawn });
    calls[0].child.stdout.emit('data', Buffer.from('{"event":"liste'));
    calls[0].child.stdout.emit('data', Buffer.from('ning","addr":"127.0.0.1:1"}\n'));
    assert.strictEqual((await p).addr, '127.0.0.1:1');
});

test('startDaemon rejects if the daemon exits early, errors, or never announces', async () => {
    let s = fakeSpawn();
    let p = nd.startDaemon({ bin: '/b', spawn: s.spawn });
    s.calls[0].child.emit('exit', 1, null);
    await assert.rejects(p, /exited early \(code 1/);

    s = fakeSpawn();
    p = nd.startDaemon({ bin: '/b', spawn: s.spawn });
    s.calls[0].child.emit('error', new Error('ENOENT'));
    await assert.rejects(p, /ENOENT/);

    s = fakeSpawn();
    p = nd.startDaemon({ bin: '/b', spawn: s.spawn, timeoutMs: 30 });
    await assert.rejects(p, /did not announce/);
    assert.ok(s.calls[0].child.killed, 'a daemon that never announces must be killed');

    await assert.rejects(nd.startDaemon({ bin: null }), /binary not found/);
});

test('ensureDaemon reuses a daemon that already answers, without spawning', async () => {
    const { srv, addr } = await fakeDaemon((req, res) => { res.end('{"status":"ok"}'); });
    try {
        const { spawn, calls } = fakeSpawn();
        const r = await nd.ensureDaemon({ bin: '/b', addr, tokenOpts: { platform: 'linux', env: {}, home: '/h', run: () => 'T' }, spawnOpts: { spawn } });
        assert.strictEqual(calls.length, 0);
        assert.strictEqual(r.child, null);
        assert.strictEqual(r.client.token, 'T');
    } finally { srv.close(); }
});

test('ensureDaemon spawns when nothing answers, then waits for health and reads the token', async () => {
    const { srv, addr: realAddr } = await fakeDaemon((req, res) => { res.end('{"status":"ok"}'); });
    try {
        const { spawn, calls } = fakeSpawn();
        const p = nd.ensureDaemon({ bin: '/b', addr: '127.0.0.1:1', tokenOpts: { platform: 'linux', env: {}, home: '/h', run: () => 'T2' }, spawnOpts: { spawn } });
        await new Promise((r) => setTimeout(r, 900)); // the reuse probe (600ms) fails first
        calls[0].child.stdout.emit('data', Buffer.from(JSON.stringify({ event: 'listening', addr: realAddr }) + '\n'));
        const r = await p;
        assert.strictEqual(r.addr, realAddr);
        assert.strictEqual(r.client.token, 'T2');
    } finally { srv.close(); }
});

// ---- static safety ----
test('node-daemon.js never uses a shell or exec() on a string', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'node-daemon.js'), 'utf8')
        .split('\n').filter((l) => !l.trim().startsWith('//') && !l.trim().startsWith('*')).join('\n');
    assert.ok(!/shell\s*:\s*true/.test(src));
    assert.ok(!/\bexec\(|\bexecSync\(/.test(src));
    assert.ok(!/bash\s+-c|'bash'|"bash"/.test(src));
});
