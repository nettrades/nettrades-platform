#!/usr/bin/env node
// =============================================================================
// FILE: scripts/node-smoke.js
// PURPOSE:
//   End-to-end smoke test of a built Node bundle on the machine it runs on,
//   through the Launcher's own client (launcher/node-daemon.js):
//     spawn daemon -> real OS keychain token (Keychain / Secret Service /
//     DPAPI, or the file fallback) -> /health -> engine preflight ->
//     /v1/gpus -> chat through the real llama-server -> wrong token is 401 ->
//     missing model is 404 -> /v1/shutdown -> no llama-server left.
//   Exits non-zero on the first failed assertion. Used by CI on real
//   Windows, macOS and Linux (x64 + arm64) runners.
// USAGE: node scripts/node-smoke.js <bundle-dir> <model.gguf> [port]
//        node scripts/node-smoke.js --service <bundle-dir>
//   --service: an installed OS service is already running on the default
//   port. Checks that the Launcher client REUSES it (no spawn), picks the
//   service token, and that it is healthy; does not stop it.
// =============================================================================
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const nd = require('../launcher/node-daemon');

const serviceMode = process.argv[2] === '--service';
const [bundle, model, port = '47899'] = process.argv.slice(serviceMode ? 3 : 2);
if (!bundle || (!model && !serviceMode)) { console.error('usage: node-smoke.js <bundle-dir> <model.gguf> [port] | --service <bundle-dir>'); process.exit(2); }
const exe = path.join(bundle, process.platform === 'win32' ? 'nettrades-netsvc.exe' : 'nettrades-netsvc');
let data = '';
if (!serviceMode) {
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-smoke-'));
    fs.mkdirSync(path.join(data, 'models'));
    fs.copyFileSync(model, path.join(data, 'models', 'smoke.gguf'));
}

let step = 0;
const ok = (cond, what, extra = '') => {
    step++;
    console.log(`${cond ? 'ok' : 'NOT OK'} ${step} - ${what}${extra ? ' :: ' + extra : ''}`);
    if (!cond) { process.exitCode = 1; throw new Error(what); }
};
const alive = (pid) => { try { process.kill(pid, 0); return true; } catch (_) { return false; } };

let daemon = null; // stopped on any failure so a failed run never hangs CI

async function serviceCheck() {
    const r = await nd.ensureDaemon({ bin: exe, addr: nd.DEFAULT_ADDR, probeMs: 30000 });
    ok(r.child === null, 'Launcher client reused the running service (did not spawn)');
    ok(r.health.service === true, 'daemon reports service mode', JSON.stringify({ v: r.health.version, tb: r.health.token_backend }));
    ok(r.tokenSource === 'service-file' || process.platform !== 'win32', 'service token selected', r.tokenSource);
    const g = await r.client.gpus();
    ok(g.status === 200, 'authenticated call with the service token', `HTTP ${g.status}`);
    let h;
    for (let i = 0; i < 240; i++) {
        h = (await r.client.health()).json;
        if (h.engine_check && h.engine_check.done) break;
        await new Promise((res) => setTimeout(res, 500));
    }
    ok(h.engine_check && h.engine_check.ok, 'service engine preflight passed', JSON.stringify(h.engine_check));
    console.log(`# all ${step} service checks passed on ${process.platform}/${process.arch}`);
}

if (serviceMode) {
    serviceCheck().catch((e) => { console.error('FAIL', e.message); process.exitCode = 1; });
} else (async () => {
    const t0 = Date.now();
    const r = await nd.ensureDaemon({
        bin: exe, addr: '127.0.0.1:' + port, probeMs: 500,
        spawnOpts: { extraArgs: ['--data-dir', data, '--llama-arg=-c', '--llama-arg=128'], timeoutMs: 60000,
            onLog: (l) => console.log('  [daemon] ' + l) },
    });
    daemon = r.child;
    ok(r.child, 'daemon spawned by the Launcher client', `in ${Date.now() - t0} ms`);
    ok(r.health.status === 'ok', 'health ok', `version=${r.health.version} token_backend=${r.health.token_backend} token_source=${r.tokenSource}`);
    const wantBackend = { win32: 'windows-dpapi', darwin: 'macos-keychain' }[process.platform];
    if (wantBackend) ok(r.health.token_backend === wantBackend, `token stored in ${wantBackend}`, r.health.token_backend);

    let h;
    for (let i = 0; i < 240; i++) { // preflight may be slow on a first run (antivirus, Gatekeeper)
        h = (await r.client.health()).json;
        if (h.engine_check && h.engine_check.done) break;
        await new Promise((res) => setTimeout(res, 500));
    }
    ok(h.engine_check && h.engine_check.ok, 'engine preflight passed', JSON.stringify(h.engine_check));

    const g = await r.client.gpus();
    ok(g.status === 200, 'GET /v1/gpus', JSON.stringify(g.json).slice(0, 300));

    const c = await r.client.chat({ model: 'smoke.gguf', max_tokens: 8, messages: [{ role: 'user', content: 'hello' }] });
    ok(c.status === 200 && c.json && c.json.choices && c.json.choices.length === 1, 'chat through llama-server', `HTTP ${c.status} ${c.text.slice(0, 160)}`);
    const pid = (await r.client.health()).json.engine.pid;
    ok(pid > 0 && alive(pid), 'llama-server running', `pid ${pid}`);

    const bad = await new nd.NodeClient(r.addr, 'f'.repeat(64)).gpus();
    ok(bad.status === 401, 'wrong token refused', `HTTP ${bad.status}`);
    const miss = await r.client.chat({ model: 'nope.gguf', messages: [] });
    ok(miss.status === 404, 'missing model is 404, never substituted', `HTTP ${miss.status}`);

    const exited = new Promise((res) => r.child.once('exit', (code) => res(code)));
    const s0 = Date.now();
    await r.client.shutdown();
    const code = await exited;
    ok(code === 0, 'daemon exits cleanly on /v1/shutdown', `code ${code} in ${Date.now() - s0} ms`);
    await new Promise((res) => setTimeout(res, 500));
    daemon = null;
    ok(!alive(pid), 'no llama-server left behind');
    console.log(`# all ${step} checks passed: bundle ${path.basename(path.resolve(bundle))} (harness on ${process.platform}/${process.arch})`);
})().catch((e) => {
    if (!process.exitCode) { console.error('FAIL', e); process.exitCode = 1; }
    if (daemon) { try { daemon.kill(); } catch (_) { } }
    setTimeout(() => process.exit(process.exitCode || 1), 3000).unref();
});
