'use strict';
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { EventEmitter } = require('node:events');
const nd = require('../node-daemon');

const T1 = 'a'.repeat(64);
const T2 = 'b'.repeat(64);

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

test('daemonBinary finds the dev bundle from build-node-bundle.sh before a bare go build', () => {
    const exists = (set) => (p) => set.includes(p);
    const dev = path.join('/repo/launcher', '..', 'nettrades-netsvc', 'nettrades-netsvc');
    const pkg = path.join('/res', 'node', 'nettrades-netsvc');
    const bundle = (dir, exe = 'nettrades-netsvc') => path.join('/repo/launcher', 'resources', 'node', dir, exe);
    const o = { env: {}, dirname: '/repo/launcher' };
    // npm start: Electron's own resources folder has no node/ in it.
    assert.strictEqual(nd.daemonBinary({ ...o, platform: 'linux', arch: 'x64', resourcesPath: '/electron/resources', exists: exists([bundle('linux-x64'), dev]) }), bundle('linux-x64'));
    assert.strictEqual(nd.daemonBinary({ ...o, platform: 'linux', arch: 'arm64', resourcesPath: undefined, exists: exists([bundle('linux-arm64')]) }), bundle('linux-arm64'));
    assert.strictEqual(nd.daemonBinary({ ...o, platform: 'darwin', arch: 'arm64', resourcesPath: undefined, exists: exists([bundle('mac-arm64')]) }), bundle('mac-arm64'));
    assert.strictEqual(nd.daemonBinary({ ...o, platform: 'win32', arch: 'x64', resourcesPath: undefined, exists: exists([bundle('win-x64', 'nettrades-netsvc.exe')]) }), bundle('win-x64', 'nettrades-netsvc.exe'));
    // Only the bundle for this machine's os/arch counts.
    assert.strictEqual(nd.daemonBinary({ ...o, platform: 'linux', arch: 'x64', resourcesPath: undefined, exists: exists([bundle('linux-arm64'), dev]) }), dev);
    // The packaged app still wins, and the env override wins over everything.
    assert.strictEqual(nd.daemonBinary({ ...o, platform: 'linux', arch: 'x64', resourcesPath: '/res', exists: exists([pkg, bundle('linux-x64')]) }), pkg);
    assert.strictEqual(nd.daemonBinary({ ...o, env: { NETTRADES_NODE_BIN: '/x/bin' }, platform: 'linux', arch: 'x64', resourcesPath: '/res', exists: exists(['/x/bin', bundle('linux-x64')]) }), '/x/bin');
});

// ---- A7: addresses ----
test('parseAddr accepts IPv4/IPv6 loopback and localhost, refuses everything else', () => {
    assert.deepStrictEqual(nd.parseAddr('127.0.0.1:47800'), { host: '127.0.0.1', port: 47800 });
    assert.deepStrictEqual(nd.parseAddr('[::1]:47800'), { host: '::1', port: 47800 });
    assert.deepStrictEqual(nd.parseAddr('localhost:1'), { host: 'localhost', port: 1 });
    for (const bad of ['192.168.1.5:47800', 'example.com:80', '[::]:1', '[fe80::1]:1', '0.0.0.0:1', '127.0.0.1', '127.0.0.1:0', '127.0.0.1:70000', '::1:80', 'x']) {
        assert.throws(() => nd.parseAddr(bad), undefined, bad);
    }
});

test('the client refuses a non-loopback daemon address', async () => {
    await assert.rejects(() => nd.request('192.168.1.5:47800', 'GET', '/health'), /non-loopback/);
    assert.throws(() => new nd.NodeClient('10.0.0.1:1', T1), /non-loopback/);
});

// ---- token contract (shared with Go) ----
test('token locations match the Go contract vectors', () => {
    const file = path.join(__dirname, '..', '..', 'nettrades-netsvc', 'internal', 'secrets', 'testdata', 'contract.json');
    const c = JSON.parse(fs.readFileSync(file, 'utf8'));
    assert.strictEqual(c.service, nd.KEYCHAIN_SERVICE);
    assert.strictEqual(c.account, nd.KEYCHAIN_ACCOUNT);
    assert.ok(c.vectors.length >= 4);
    for (const v of c.vectors) {
        const got = nd.tokenLocations({ goos: v.env.goos, home: v.env.home, xdgConfig: v.env.xdg_config, localAppData: v.env.local_app_data, programData: v.env.program_data });
        assert.deepStrictEqual(got, v.want, v.env.goos);
    }
});

test('macOS reads the Keychain with an argument array', () => {
    const calls = [];
    const c = nd.readTokenCandidates({ platform: 'darwin', env: {}, home: '/h', run: (cmd, a) => { calls.push([cmd, a]); return T1 + '\n'; }, readFile: () => { throw new Error('none'); } });
    assert.deepStrictEqual(c, [{ source: 'macos-keychain', token: T1 }]);
    assert.deepStrictEqual(calls[0], ['security', ['find-generic-password', '-s', 'ai.nettrades.node', '-a', 'daemon-api-token', '-w']]);
});

test('Linux reads Secret Service via secret-tool, then the fallback file', () => {
    const calls = [];
    const c = nd.readTokenCandidates({ platform: 'linux', env: { XDG_CONFIG_HOME: '/cfg' }, home: '/h',
        run: (cmd, a) => { calls.push([cmd, a]); return T1; },
        readFile: (p) => { assert.strictEqual(p, '/cfg/NETTRADES/node-token'); return T2 + '\n'; } });
    assert.deepStrictEqual(c.map((x) => x.source), ['secret-service', 'file']);
    assert.deepStrictEqual(calls[0], ['secret-tool', ['lookup', 'service', 'ai.nettrades.node', 'account', 'daemon-api-token']]);
});

test('Windows decrypts the DPAPI blob; the path is passed in the environment, not the script', () => {
    let seen;
    const c = nd.readTokenCandidates({
        platform: 'win32', env: { LOCALAPPDATA: 'C:\\Users\\a b\\AppData\\Local', PATH: 'p' }, home: 'C:\\Users\\a',
        run: (cmd, a, o) => { seen = { cmd, a, o }; return T1; }, readFile: () => { throw new Error('x'); },
    });
    assert.deepStrictEqual(c, [{ source: 'windows-dpapi', token: T1 }]);
    assert.strictEqual(seen.cmd, 'powershell.exe');
    assert.strictEqual(seen.o.env.NT_DPAPI_FILE, 'C:\\Users\\a b\\AppData\\Local\\NETTRADES\\node-token.dpapi');
    assert.ok(!seen.a.join(' ').includes('a b'), 'user path must not be interpolated into the script');
});

test('malformed tokens are ignored, and none at all is an error', () => {
    const fail = () => { throw new Error('x'); };
    assert.deepStrictEqual(nd.readTokenCandidates({ platform: 'linux', env: {}, home: '/h', run: () => 'short', readFile: () => '' }), []);
    assert.throws(() => nd.readToken({ platform: 'linux', env: {}, home: '/h', run: fail, readFile: fail }), /token not found/);
});

test('service token is preferred only when asked', () => {
    const args = { platform: 'win32', env: { LOCALAPPDATA: 'C:\\L', PROGRAMDATA: 'C:\\PD' }, home: 'h', run: () => T1,
        readFile: (p) => (p.endsWith('\\node\\token') ? T2 : '') };
    assert.deepStrictEqual(nd.readTokenCandidates(args).map((c) => c.source), ['windows-dpapi', 'service-file']);
    assert.deepStrictEqual(nd.readTokenCandidates({ ...args, preferService: true }).map((c) => c.source), ['service-file', 'windows-dpapi']);
});

// ---- fake daemon ----
function fakeDaemon(handler, host = '127.0.0.1') {
    return new Promise((resolve) => {
        const srv = http.createServer(handler);
        srv.listen(0, host, () => resolve({ srv, addr: host + ':' + srv.address().port }));
    });
}
const okHealth = (extra = {}) => JSON.stringify({ status: 'ok', ...extra });

// ---- A9: token selection ----
test('a stale DPAPI token does not shadow the valid service token', async () => {
    const { srv, addr } = await fakeDaemon((req, res) => {
        if (req.url === '/health') return res.end(okHealth({ service: true }));
        res.statusCode = req.headers.authorization === 'Bearer ' + T2 ? 200 : 401;
        res.end('{}');
    });
    try {
        const cands = nd.readTokenCandidates({ platform: 'win32', env: { LOCALAPPDATA: 'C:\\L', PROGRAMDATA: 'C:\\PD' }, home: 'h',
            run: () => T1 /* stale */, readFile: (p) => (p.endsWith('\\node\\token') ? T2 : '') });
        assert.strictEqual(cands[0].token, T1, 'stale token comes first without preferService');
        const chosen = await nd.selectToken(addr, cands);
        assert.deepStrictEqual(chosen, { source: 'service-file', token: T2 });
        await assert.rejects(() => nd.selectToken(addr, [{ source: 'x', token: T1 }]), /none of the stored tokens/);
    } finally { srv.close(); }
});

// ---- A1: timeouts ----
test('chat waits for a slow model load while short calls still time out', async () => {
    const { srv, addr } = await fakeDaemon((req, res) => {
        const delay = req.url === '/v1/chat/completions' ? 600 : req.url === '/v1/gpus' ? 600 : 0;
        setTimeout(() => res.end('{"ok":true}'), delay);
    });
    try {
        const c = new nd.NodeClient(addr, T1, { timeoutMs: 200, chatTimeoutMs: 3000 });
        const r = await c.chat({ model: 'a.gguf', messages: [] });
        assert.strictEqual(r.status, 200, 'chat must survive a 600 ms "model load"');
        await assert.rejects(() => c.gpus(), /timed out after 200 ms/);
    } finally { srv.close(); }
});

test('default timeouts: short calls 5 s, chat at least 180 s and above ReadyWithin', () => {
    assert.strictEqual(nd.SHORT_TIMEOUT_MS, 5000);
    assert.ok(nd.CHAT_TIMEOUT_MS >= 180000);
    const c = new nd.NodeClient('127.0.0.1:1', T1);
    assert.strictEqual(c.timeoutMs, 5000);
    assert.ok(c.chatTimeoutMs >= 180000);
    assert.strictEqual(nd.chatTimeoutFor({ ready_within_seconds: 120 }), 240000);
    assert.strictEqual(nd.chatTimeoutFor({ ready_within_seconds: 600 }), 720000);
    assert.strictEqual(nd.chatTimeoutFor(null), 180000);
});

// ---- client routes ----
test('NodeClient sends the bearer token on /v1 routes and none on /health', async () => {
    const seen = [];
    const { srv, addr } = await fakeDaemon((req, res) => {
        let b = ''; req.on('data', (c) => { b += c; });
        req.on('end', () => { seen.push({ m: req.method, u: req.url, a: req.headers.authorization, b }); res.end('{"ok":true}'); });
    });
    try {
        const c = new nd.NodeClient(addr, 'T');
        await c.health(); await c.gpus(); await c.models();
        await c.download('https://h/x.gguf', 'x.gguf', 'ab'); await c.download('https://h/y.gguf', 'y.gguf', '', true);
        await c.downloadStatus('j 1'); await c.wireguardStatus(); await c.wireguardAction('start'); await c.shutdown();
        await assert.rejects(() => c.wireguardAction('rm -rf'), /bad action/);
        assert.strictEqual(seen[0].a, undefined);
        assert.ok(seen.slice(1).every((s) => s.a === 'Bearer T'));
        assert.deepStrictEqual(seen.map((s) => s.m + ' ' + s.u), [
            'GET /health', 'GET /v1/gpus', 'GET /v1/models', 'POST /v1/models/download', 'POST /v1/models/download',
            'GET /v1/models/download/j%201', 'GET /v1/wireguard', 'POST /v1/wireguard/start', 'POST /v1/shutdown']);
        assert.deepStrictEqual(JSON.parse(seen[3].b), { url: 'https://h/x.gguf', filename: 'x.gguf', sha256: 'ab' });
        assert.deepStrictEqual(JSON.parse(seen[4].b), { url: 'https://h/y.gguf', filename: 'y.gguf', allow_unverified: true });
    } finally { srv.close(); }
});

test('waitHealthy retries until the daemon answers, and times out otherwise', async () => {
    let n = 0;
    const { srv, addr } = await fakeDaemon((req, res) => { n++; res.statusCode = n < 3 ? 503 : 200; res.end(okHealth()); });
    try {
        const j = await nd.waitHealthy(addr, { timeoutMs: 5000, intervalMs: 10 });
        assert.strictEqual(j.status, 'ok');
        assert.ok(n >= 3);
    } finally { srv.close(); }
    await assert.rejects(() => nd.waitHealthy('127.0.0.1:1', { timeoutMs: 150, intervalMs: 20 }), /did not become healthy/);
});

// ---- spawn ----
function fakeSpawn(onSpawn = () => { }) {
    const calls = [];
    const spawn = (bin, args, opts) => {
        const child = new EventEmitter();
        child.stdout = new EventEmitter(); child.stderr = new EventEmitter();
        child.kill = () => { child.killed = true; };
        calls.push({ bin, args, opts, child });
        setImmediate(() => onSpawn(child, args));
        return child;
    };
    return { spawn, calls };
}

test('startDaemon spawns with an argument array, no shell, and resolves on the listening line', async () => {
    const { spawn, calls } = fakeSpawn();
    const logs = [];
    const p = nd.startDaemon({ bin: '/opt/nettrades-netsvc', addr: '127.0.0.1:0', extraArgs: ['--data-dir', '/d d'], spawn, onLog: (l) => logs.push(l) });
    const { child, args, opts } = calls[0];
    assert.deepStrictEqual(args, ['run', '--exit-with-parent', '--addr', '127.0.0.1:0', '--data-dir', '/d d']);
    assert.ok(!opts.shell, 'must not use a shell');
    // stdin must be a pipe the Launcher holds open: its closing is how the
    // daemon learns that the Launcher has gone (crash, kill -9).
    assert.deepStrictEqual(opts.stdio, ['pipe', 'pipe', 'pipe']);
    child.stdout.emit('data', Buffer.from('starting up\n{"event":"listening","addr":"127.0.0.1:5555","token_backend":"secret-service"}\n'));
    const r = await p;
    assert.strictEqual(r.addr, '127.0.0.1:5555');
    assert.deepStrictEqual(logs, ['starting up']);
});

test('startDaemon rejects on early exit (flagging address-in-use), error, or silence', async () => {
    let s = fakeSpawn();
    let p = nd.startDaemon({ bin: '/b', spawn: s.spawn });
    s.calls[0].child.stderr.emit('data', Buffer.from('listen tcp 127.0.0.1:47800: bind: address already in use\n'));
    s.calls[0].child.emit('exit', 1, null);
    await assert.rejects(p, (e) => /exited early \(code 1/.test(e.message) && e.addrInUse === true);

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

const tokenOpts = { platform: 'linux', env: {}, home: '/h', run: () => T1, readFile: () => { throw new Error('x'); } };
const acceptT1 = (req, res) => {
    if (req.url === '/health') return res.end(okHealth({ ready_within_seconds: 300 }));
    res.statusCode = req.headers.authorization === 'Bearer ' + T1 ? 200 : 401; res.end('{}');
};

// ---- A8: probe race ----
test('ensureDaemon reuses a service that is still starting instead of spawning a second daemon', async () => {
    const srv = http.createServer(acceptT1);
    const port = await new Promise((r) => { const t = http.createServer(); t.listen(0, '127.0.0.1', () => { const p = t.address().port; t.close(() => r(p)); }); });
    setTimeout(() => srv.listen(port, '127.0.0.1'), 1200); // "service starting at login"
    try {
        const { spawn, calls } = fakeSpawn();
        const r = await nd.ensureDaemon({ bin: '/b', addr: '127.0.0.1:' + port, tokenOpts, spawnOpts: { spawn } });
        assert.strictEqual(calls.length, 0, 'must not spawn while the service is coming up');
        assert.strictEqual(r.child, null);
        assert.strictEqual(r.client.chatTimeoutMs, 420000, 'chat timeout follows ready_within_seconds');
    } finally { srv.close(); }
});

test('ensureDaemon reuses the winner when its own spawn hits address-in-use', async () => {
    const srv = http.createServer(acceptT1);
    const port = await new Promise((r) => { const t = http.createServer(); t.listen(0, '127.0.0.1', () => { const p = t.address().port; t.close(() => r(p)); }); });
    try {
        const { spawn, calls } = fakeSpawn((child) => {
            srv.listen(port, '127.0.0.1'); // the service wins the race
            child.stderr.emit('data', Buffer.from('bind: address already in use\n'));
            child.emit('exit', 1, null);
        });
        const r = await nd.ensureDaemon({ bin: '/b', addr: '127.0.0.1:' + port, tokenOpts, spawnOpts: { spawn }, probeMs: 300 });
        assert.strictEqual(calls.length, 1);
        assert.strictEqual(r.child, null, 'the other daemon is reused');
        assert.strictEqual(r.tokenSource, 'secret-service');
    } finally { srv.close(); }
});

test('ensureDaemon spawns when nothing answers, then authenticates', async () => {
    const { srv, addr: realAddr } = await fakeDaemon(acceptT1);
    try {
        const { spawn, calls } = fakeSpawn((child) => child.stdout.emit('data', Buffer.from(JSON.stringify({ event: 'listening', addr: realAddr }) + '\n')));
        const r = await nd.ensureDaemon({ bin: '/b', addr: '127.0.0.1:1', tokenOpts, spawnOpts: { spawn }, probeMs: 300 });
        assert.strictEqual(calls.length, 1);
        assert.strictEqual(r.addr, realAddr);
        assert.strictEqual(r.client.token, T1);
    } finally { srv.close(); }
});

// ---- service install ----
test('winQuoteArg follows CommandLineToArgvW rules', () => {
    assert.strictEqual(nd.winQuoteArg('install'), 'install');
    assert.strictEqual(nd.winQuoteArg('ACME\\ada lovelace'), '"ACME\\ada lovelace"');
    assert.strictEqual(nd.winQuoteArg('a"b'), '"a\\"b"');
    assert.strictEqual(nd.winQuoteArg('C:\\dir with space\\'), '"C:\\dir with space\\\\"');
    assert.strictEqual(nd.winQuoteArg(''), '""');
});

test('installService: per-user on Linux/macOS, one elevation prompt on Windows, no interpolation', async () => {
    const calls = [];
    const run = async (cmd, args, opts) => { calls.push({ cmd, args, opts }); return { code: 0, output: '' }; };
    await nd.installService({ bin: '/opt/n', platform: 'linux', run });
    assert.deepStrictEqual(calls[0], { cmd: '/opt/n', args: ['install'], opts: undefined });

    await nd.installService({ bin: 'C:\\Program Files\\N\\nettrades-netsvc.exe', platform: 'win32', env: { USERDOMAIN: 'ACME' }, user: 'ada', run });
    const w = calls[1];
    assert.strictEqual(w.cmd, 'powershell.exe');
    assert.ok(w.args.includes(nd.ELEVATE_SCRIPT));
    assert.ok(!w.args.join(' ').includes('Program Files'), 'paths travel in the environment, not the script');
    assert.strictEqual(w.opts.env.NT_EXE, 'C:\\Program Files\\N\\nettrades-netsvc.exe');
    assert.strictEqual(w.opts.env.NT_ARGLINE, 'install --grant-user ACME\\ada');
    await assert.rejects(() => nd.installService({ bin: 'x', platform: 'win32', env: {}, user: 'a;b&c', run }), /unexpected Windows user/);
});

// ---- static safety ----
test('node-daemon.js and preload.js never use a shell or exec() on a string', () => {
    for (const f of ['node-daemon.js', 'preload.js']) {
        const src = fs.readFileSync(path.join(__dirname, '..', f), 'utf8')
            .split('\n').filter((l) => !l.trim().startsWith('//') && !l.trim().startsWith('*')).join('\n');
        assert.ok(!/shell\s*:\s*true/.test(src), f + ': shell:true');
        // child_process.exec / execSync take a shell string. (RegExp#exec is fine.)
        assert.ok(!/(childProcess|child_process|\bcp)\.exec(Sync)?\(|(^|[^.\w])exec(Sync)?\(|\{[^}]*\bexec(Sync)?\b[^}]*\}\s*=\s*require\(['"]child_process/m.test(src), f + ': exec on a string');
        assert.ok(!/bash\s+-c|'bash'|"bash"/.test(src), f + ': bash');
    }
    const pre = fs.readFileSync(path.join(__dirname, '..', 'preload.js'), 'utf8');
    assert.ok(!/child_process/.test(pre), 'preload must not touch child_process');
    // The daemon API token must never be reachable from the renderer.
    assert.ok(!/node-token|daemon-api-token|readToken|nodeToken|apiToken|readTokenCandidates/.test(pre.replace(/\/\/.*$/gm, '')),
        'preload must not expose the daemon API token');
});

test('service update is offered only for an installed service with a different version', () => {
    assert.strictEqual(nd.bundledVersion('/r/node/nettrades-netsvc', { readFile: (p) => { assert.strictEqual(p, path.join('/r/node', 'VERSION')); return '1.2.0\n'; } }), '1.2.0');
    assert.strictEqual(nd.bundledVersion(null), '');
    assert.strictEqual(nd.bundledVersion('/x/b', { readFile: () => { throw new Error('none'); } }), '');
    assert.strictEqual(nd.serviceUpdateAvailable({ service: true, version: '1.1.0' }, '1.2.0'), true);
    assert.strictEqual(nd.serviceUpdateAvailable({ service: true, version: '1.2.0' }, '1.2.0'), false);
    assert.strictEqual(nd.serviceUpdateAvailable({ service: false, version: '1.1.0' }, '1.2.0'), false);
    assert.strictEqual(nd.serviceUpdateAvailable({ service: true, version: '1.1.0' }, ''), false);
});

test('unloadModel posts to /v1/models/unload with the token (retest A4)', async () => {
    const seen = [];
    const { srv, addr } = await fakeDaemon((req, res) => {
        seen.push(`${req.method} ${req.url} ${req.headers.authorization}`);
        res.end('{"unloaded":"a.gguf"}');
    });
    try {
        const r = await new nd.NodeClient(addr, 'T').unloadModel();
        assert.deepStrictEqual(seen, ['POST /v1/models/unload Bearer T']);
        assert.strictEqual(r.json.unloaded, 'a.gguf');
    } finally { srv.close(); }
});
