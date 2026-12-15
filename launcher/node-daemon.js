// =============================================================================
// FILE: launcher/node-daemon.js
// PURPOSE:
//   Launcher side of the Node daemon (issue #70, ADR-030, node-architecture.md).
//
//   The Launcher spawns the Go daemon (`nettrades-netsvc[.exe] run`); the
//   daemon spawns llama-server. This module:
//     - finds the daemon binary shipped in the installer;
//     - spawns it with an ARGUMENT ARRAY (never a shell string, README-AGENT
//       rule 20) and waits for its "listening" line;
//     - reads the daemon's API token from the OS keychain (macOS Keychain,
//       Linux Secret Service, Windows DPAPI) - the token never goes through
//       .env, the renderer, or the daemon's stdout;
//     - polls /health and /v1/gpus;
//     - shuts the daemon down through POST /v1/shutdown.
//   It has no third-party dependencies and no Electron imports, so it is unit
//   tested with node:test. Every side effect (spawn, run, http, fs) is
//   injectable.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const path = require('path');
const os = require('os');
const fs = require('fs');
const http = require('http');
const childProcess = require('child_process');

const DEFAULT_ADDR = '127.0.0.1:47800';
// Must match nettrades-netsvc/internal/secrets.
const KEYCHAIN_SERVICE = 'ai.nettrades.node';
const KEYCHAIN_ACCOUNT = 'daemon-api-token';

// ---------------------------------------------------------------------------
// Binary location
// ---------------------------------------------------------------------------

/** Path of the daemon binary: packaged (resources/node), env override, or dev build. */
function daemonBinary({ platform = process.platform, resourcesPath = process.resourcesPath,
    env = process.env, exists = fs.existsSync, dirname = __dirname } = {}) {
    const exe = platform === 'win32' ? 'nettrades-netsvc.exe' : 'nettrades-netsvc';
    const candidates = [];
    if (env.NETTRADES_NODE_BIN) candidates.push(env.NETTRADES_NODE_BIN);
    if (resourcesPath) candidates.push(path.join(resourcesPath, 'node', exe));
    candidates.push(path.join(dirname, '..', 'nettrades-netsvc', exe));
    for (const c of candidates) if (exists(c)) return c;
    return null;
}

// ---------------------------------------------------------------------------
// Token (OS keychain)
// ---------------------------------------------------------------------------

// Constant PowerShell body. The blob path arrives through the environment, so
// no user-controlled text is ever interpolated into the script.
const DPAPI_SCRIPT =
    '$b=[IO.File]::ReadAllBytes($env:NT_DPAPI_FILE);' +
    'Add-Type -AssemblyName System.Security;' +
    '$p=[Security.Cryptography.ProtectedData]::Unprotect($b,$null,"CurrentUser");' +
    '[Text.Encoding]::UTF8.GetString($p)';

function fallbackTokenFiles({ platform, env, home }) {
    if (platform === 'win32') {
        const files = [];
        if (env.PROGRAMDATA) files.push(path.join(env.PROGRAMDATA, 'NETTRADES', 'node', 'token')); // service mode
        return files;
    }
    if (platform === 'darwin') return [path.join(home, 'Library', 'Application Support', 'NETTRADES', 'node-token')];
    const base = env.XDG_CONFIG_HOME || path.join(home, '.config');
    return [path.join(base, 'NETTRADES', 'node-token')];
}

/**
 * Read the daemon's API token. Order: OS keychain, then the 0600 fallback file
 * the daemon uses when no keychain exists. Throws if none holds a token.
 * `run(cmd, argsArray, opts)` must return stdout as a string and throw on a
 * non-zero exit.
 */
function readToken({ platform = process.platform, env = process.env, home = os.homedir(),
    run = (c, a, o) => childProcess.execFileSync(c, a, { encoding: 'utf8', timeout: 10000, windowsHide: true, ...o }),
    readFile = (p) => fs.readFileSync(p, 'utf8') } = {}) {
    const tries = [];
    if (platform === 'darwin') {
        tries.push(() => run('security', ['find-generic-password', '-s', KEYCHAIN_SERVICE, '-a', KEYCHAIN_ACCOUNT, '-w']));
    } else if (platform === 'linux') {
        tries.push(() => run('secret-tool', ['lookup', 'service', KEYCHAIN_SERVICE, 'account', KEYCHAIN_ACCOUNT]));
    } else if (platform === 'win32' && env.LOCALAPPDATA) {
        const blob = path.join(env.LOCALAPPDATA, 'NETTRADES', 'node-token.dpapi');
        tries.push(() => run('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', DPAPI_SCRIPT],
            { env: { ...env, NT_DPAPI_FILE: blob } }));
    }
    for (const f of fallbackTokenFiles({ platform, env, home })) tries.push(() => readFile(f));
    for (const t of tries) {
        try {
            const tok = String(t()).trim();
            if (tok) return tok;
        } catch (_) { /* try the next source */ }
    }
    throw new Error('daemon API token not found in the OS keychain');
}

// ---------------------------------------------------------------------------
// HTTP client for the daemon API (127.0.0.1 only)
// ---------------------------------------------------------------------------

function request(addr, method, urlPath, { token, body, timeoutMs = 5000, httpImpl = http } = {}) {
    return new Promise((resolve, reject) => {
        const [host, port] = addr.split(':');
        if (host !== '127.0.0.1' && host !== 'localhost' && host !== '[::1]') {
            reject(new Error('refusing non-loopback daemon address: ' + addr));
            return;
        }
        const payload = body === undefined ? undefined : JSON.stringify(body);
        const headers = {};
        if (token) headers.Authorization = 'Bearer ' + token;
        if (payload !== undefined) {
            headers['Content-Type'] = 'application/json';
            headers['Content-Length'] = Buffer.byteLength(payload);
        }
        const req = httpImpl.request({ host, port: Number(port), method, path: urlPath, headers, agent: false, timeout: timeoutMs }, (res) => {
            let data = '';
            res.setEncoding('utf8');
            res.on('data', (c) => { data += c; });
            res.on('end', () => {
                let json = null;
                try { json = data ? JSON.parse(data) : null; } catch (_) { /* leave null */ }
                resolve({ status: res.statusCode, json, text: data });
            });
        });
        req.on('timeout', () => req.destroy(new Error('daemon request timed out')));
        req.on('error', reject);
        if (payload !== undefined) req.write(payload);
        req.end();
    });
}

class NodeClient {
    constructor(addr, token, opts = {}) { this.addr = addr; this.token = token; this.opts = opts; }
    _r(method, p, body) { return request(this.addr, method, p, { token: this.token, body, ...this.opts }); }
    health() { return request(this.addr, 'GET', '/health', this.opts); } // no token needed
    gpus() { return this._r('GET', '/v1/gpus'); }
    models() { return this._r('GET', '/v1/models'); }
    download(url, filename, sha256) { return this._r('POST', '/v1/models/download', { url, filename, ...(sha256 ? { sha256 } : {}) }); }
    downloadStatus(id) { return this._r('GET', '/v1/models/download/' + encodeURIComponent(id)); }
    // Non-streaming chat. (Streaming to the renderer is a follow-up.)
    chat(body) { return this._r('POST', '/v1/chat/completions', { ...body, stream: false }); }
    shutdown() { return this._r('POST', '/v1/shutdown'); }
}

/** Poll /health until it answers 200 or the deadline passes. */
async function waitHealthy(addr, { timeoutMs = 15000, intervalMs = 200, opts = {}, now = Date.now, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) } = {}) {
    const deadline = now() + timeoutMs;
    let last = 'no answer';
    while (now() < deadline) {
        try {
            const r = await request(addr, 'GET', '/health', { timeoutMs: 1000, ...opts });
            if (r.status === 200) return r.json;
            last = 'status ' + r.status;
        } catch (e) { last = e.message; }
        await sleep(intervalMs);
    }
    throw new Error('daemon did not become healthy: ' + last);
}

// ---------------------------------------------------------------------------
// Spawn
// ---------------------------------------------------------------------------

/**
 * Spawn `<bin> run --addr <addr> [extra]` and resolve with { child, addr } once
 * the daemon prints its {"event":"listening"} line. Arguments are an array.
 */
function startDaemon({ bin, addr = DEFAULT_ADDR, extraArgs = [], spawn = childProcess.spawn, timeoutMs = 15000, onLog = () => { } } = {}) {
    if (!bin) return Promise.reject(new Error('nettrades-netsvc binary not found'));
    return new Promise((resolve, reject) => {
        const child = spawn(bin, ['run', '--addr', addr, ...extraArgs], { stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
        let buf = '', settled = false;
        const finish = (fn, v) => { if (!settled) { settled = true; clearTimeout(timer); fn(v); } };
        const timer = setTimeout(() => { try { child.kill(); } catch (_) { } finish(reject, new Error('daemon did not announce itself in time')); }, timeoutMs);
        child.stdout.on('data', (c) => {
            buf += c.toString();
            let i;
            while ((i = buf.indexOf('\n')) >= 0) {
                const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
                try {
                    const ev = JSON.parse(line);
                    if (ev.event === 'listening') { finish(resolve, { child, addr: ev.addr, tokenBackend: ev.token_backend }); continue; }
                } catch (_) { /* not JSON: ordinary log text */ }
                if (line) onLog(line);
            }
        });
        child.stderr.on('data', (c) => onLog(c.toString().trimEnd()));
        child.on('error', (e) => finish(reject, e));
        child.on('exit', (code, sig) => finish(reject, new Error(`daemon exited early (code ${code}, signal ${sig})`)));
    });
}

/**
 * Make sure a daemon is running. Reuses one that already answers on `addr`
 * (for example the installed OS service), otherwise spawns one. Returns a
 * NodeClient plus the spawned child (null when reused).
 */
async function ensureDaemon({ bin = daemonBinary(), addr = DEFAULT_ADDR, tokenOpts = {}, spawnOpts = {}, httpOpts = {} } = {}) {
    let child = null, boundAddr = addr;
    try {
        await waitHealthy(addr, { timeoutMs: 600, intervalMs: 100, opts: httpOpts });
    } catch (_) {
        const started = await startDaemon({ bin, addr, ...spawnOpts });
        child = started.child; boundAddr = started.addr;
        await waitHealthy(boundAddr, { opts: httpOpts });
    }
    const token = readToken(tokenOpts);
    return { client: new NodeClient(boundAddr, token, httpOpts), child, addr: boundAddr };
}

module.exports = {
    DEFAULT_ADDR, KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT, DPAPI_SCRIPT,
    daemonBinary, readToken, request, NodeClient, waitHealthy, startDaemon, ensureDaemon,
};
