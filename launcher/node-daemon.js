// =============================================================================
// FILE: launcher/node-daemon.js
// PURPOSE:
//   Launcher side of the Node daemon (issue #70, ADR-030, node-architecture.md).
//
//   The Launcher spawns the Go daemon (`nettrades-node[.exe] run`); the
//   daemon spawns llama-server. This module:
//     - finds the daemon binary shipped in the installer;
//     - spawns it with an ARGUMENT ARRAY (never a shell string) and
//       waits for its "listening" line;
//     - reads the daemon's API token from the OS keychain (macOS Keychain,
//       Linux Secret Service, Windows DPAPI) - the token never goes through
//       .env, the renderer, or the daemon's stdout;
//     - polls /health, picks the token the daemon actually accepts
//       (GET /v1/gpus), and wraps the API (models, downloads, chat,
//       WireGuard);
//     - registers the daemon as an OS service on request;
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
const { readChat, STREAM_IDLE_MS, STREAM_MAX_BYTES } = require('./chat-stream');
const { requestOf } = require('./agent-view');
const childProcess = require('child_process');

const DEFAULT_ADDR = '127.0.0.1:47800';
// Must match nettrades-node/internal/secrets (and testdata/contract.json).
const KEYCHAIN_SERVICE = 'ai.nettrades.node';
const KEYCHAIN_ACCOUNT = 'daemon-api-token';

// Timeouts. Short calls fail fast so a dead daemon is noticed quickly. A chat
// request may have to wait for llama-server to load the model: the daemon
// allows ReadyWithin (120 s by default, reported by GET /health as
// ready_within_seconds) and then generation time, so chat gets ReadyWithin
// plus a generous margin, never less than CHAT_TIMEOUT_MS.
const SHORT_TIMEOUT_MS = 5000;
const CHAT_TIMEOUT_MS = 180000;
const CHAT_MARGIN_MS = 120000;

const TOKEN_RE = /^[0-9a-f]{64}$/;

// ---------------------------------------------------------------------------
// Binary location
// ---------------------------------------------------------------------------

// electron-builder's ${os} names, as used by scripts/build-node-bundle.sh.
const BUNDLE_OS = { linux: 'linux', darwin: 'mac', win32: 'win' };

/**
 * Path of the daemon binary, first that exists:
 *  1. NETTRADES_NODE_BIN;
 *  2. packaged app: <resources>/node/;
 *  3. `npm start` after scripts/build-node-bundle.sh:
 *     launcher/resources/node/<os>-<arch>/ (has llama-server next to it);
 *  4. a bare `go build` in nettrades-node/ (no llama-server).
 */
function daemonBinary({ platform = process.platform, arch = process.arch, resourcesPath = process.resourcesPath,
    env = process.env, exists = fs.existsSync, dirname = __dirname } = {}) {
    const exe = platform === 'win32' ? 'nettrades-node.exe' : 'nettrades-node';
    const candidates = [];
    if (env.NETTRADES_NODE_BIN) candidates.push(env.NETTRADES_NODE_BIN);
    if (resourcesPath) candidates.push(path.join(resourcesPath, 'node', exe));
    if (BUNDLE_OS[platform]) candidates.push(path.join(dirname, 'resources', 'node', `${BUNDLE_OS[platform]}-${arch}`, exe));
    candidates.push(path.join(dirname, '..', 'nettrades-node', exe));
    for (const c of candidates) if (exists(c)) return c;
    return null;
}

/** VERSION of the bundle shipped with this Launcher ('' if unknown). */
function bundledVersion(bin, { readFile = (p) => fs.readFileSync(p, 'utf8') } = {}) {
    if (!bin) return '';
    try { return String(readFile(path.join(path.dirname(bin), 'VERSION'))).trim(); } catch (_) { return ''; }
}

/**
 * Whether the running daemon is an installed service older (or newer) than
 * the bundle this Launcher ships. A daemon the Launcher spawned itself is
 * always the bundled one, so no update applies.
 */
function serviceUpdateAvailable(health, bundled) {
    return !!(health && health.service === true && bundled && health.version && health.version !== bundled);
}

// ---------------------------------------------------------------------------
// Addresses (127.0.0.1, localhost or [::1] only)
// ---------------------------------------------------------------------------

/** Parse "host:port" / "[v6]:port". Throws unless the host is loopback. */
function parseAddr(addr) {
    const m = /^(?:\[([^\]]+)\]|([^:\[\]]+)):(\d{1,5})$/.exec(String(addr));
    if (!m) throw new Error('bad daemon address: ' + addr);
    const host = m[1] || m[2];
    const port = Number(m[3]);
    if (port < 1 || port > 65535) throw new Error('bad daemon port: ' + addr);
    if (!['127.0.0.1', 'localhost', '::1'].includes(host)) {
        throw new Error('refusing non-loopback daemon address: ' + addr);
    }
    return { host, port };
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

/**
 * Every token location for one OS. Mirrors secrets.LocationsFor in Go; both
 * are tested against nettrades-node/internal/secrets/testdata/contract.json.
 * `goos` uses Go names (linux | darwin | windows).
 */
function tokenLocations({ goos, home = '', xdgConfig = '', localAppData = '', programData = '' }) {
    const j = (sep, ...p) => p.join(sep);
    if (goos === 'windows') {
        return {
            keychain: 'windows-dpapi',
            dpapi_file: localAppData ? j('\\', localAppData, 'NETTRADES', 'node-token.dpapi') : '',
            fallback_file: localAppData ? j('\\', localAppData, 'NETTRADES', 'node-token') : '',
            service_file: programData ? j('\\', programData, 'NETTRADES', 'node', 'token') : '',
        };
    }
    if (goos === 'darwin') {
        return { keychain: 'macos-keychain', dpapi_file: '', fallback_file: j('/', home, 'Library', 'Application Support', 'NETTRADES', 'node-token'), service_file: '' };
    }
    const base = xdgConfig || j('/', home, '.config');
    return { keychain: 'secret-service', dpapi_file: '', fallback_file: j('/', base, 'NETTRADES', 'node-token'), service_file: '' };
}

const GOOS = { win32: 'windows', darwin: 'darwin', linux: 'linux' };

/**
 * Read every token the daemon could be using, as [{ source, token }].
 * `preferService` puts the Windows service token first (used when the daemon
 * that answered is the installed service). Only well-formed tokens are
 * returned. `run(cmd, argsArray, opts)` returns stdout and throws on failure.
 */
function readTokenCandidates({ platform = process.platform, env = process.env, home = os.homedir(), preferService = false,
    run = (c, a, o) => childProcess.execFileSync(c, a, { encoding: 'utf8', timeout: 10000, windowsHide: true, ...o }),
    readFile = (p) => fs.readFileSync(p, 'utf8') } = {}) {
    const loc = tokenLocations({ goos: GOOS[platform] || platform, home, xdgConfig: env.XDG_CONFIG_HOME, localAppData: env.LOCALAPPDATA, programData: env.PROGRAMDATA });
    const sources = [];
    if (loc.keychain === 'macos-keychain') {
        sources.push(['macos-keychain', () => run('security', ['find-generic-password', '-s', KEYCHAIN_SERVICE, '-a', KEYCHAIN_ACCOUNT, '-w'])]);
    } else if (loc.keychain === 'secret-service') {
        sources.push(['secret-service', () => run('secret-tool', ['lookup', 'service', KEYCHAIN_SERVICE, 'account', KEYCHAIN_ACCOUNT])]);
    } else if (loc.dpapi_file) {
        sources.push(['windows-dpapi', () => run('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', DPAPI_SCRIPT],
            { env: { ...env, NT_DPAPI_FILE: loc.dpapi_file } })]);
    }
    if (loc.fallback_file) sources.push(['file', () => readFile(loc.fallback_file)]);
    if (loc.service_file) {
        const svc = ['service-file', () => readFile(loc.service_file)];
        if (preferService) sources.unshift(svc); else sources.push(svc);
    }
    const out = [];
    for (const [source, get] of sources) {
        try {
            const tok = String(get()).trim();
            if (TOKEN_RE.test(tok) && !out.some((c) => c.token === tok)) out.push({ source, token: tok });
        } catch (_) { /* source absent or unreadable: try the next */ }
    }
    return out;
}

/** First candidate, for callers that cannot probe. Throws if there is none. */
function readToken(opts = {}) {
    const c = readTokenCandidates(opts);
    if (!c.length) throw new Error('daemon API token not found in the OS keychain');
    return c[0].token;
}

// ---------------------------------------------------------------------------
// HTTP client for the daemon API (loopback only)
// ---------------------------------------------------------------------------

function request(addr, method, urlPath, { token, body, timeoutMs = SHORT_TIMEOUT_MS, httpImpl = http } = {}) {
    return new Promise((resolve, reject) => {
        let target;
        try { target = parseAddr(addr); } catch (e) { reject(e); return; }
        const file = Buffer.isBuffer(body);
        const payload = body === undefined || file ? body : JSON.stringify(body);
        const headers = {};
        if (token) headers.Authorization = 'Bearer ' + token;
        if (payload !== undefined) {
            headers['Content-Type'] = file ? 'application/octet-stream' : 'application/json';
            headers['Content-Length'] = Buffer.byteLength(payload);
        }
        const req = httpImpl.request({ host: target.host, port: target.port, method, path: urlPath, headers, agent: false, timeout: timeoutMs }, (res) => {
            let data = '';
            res.setEncoding('utf8');
            res.on('data', (c) => { data += c; });
            res.on('end', () => {
                let json = null;
                try { json = data ? JSON.parse(data) : null; } catch (_) { /* leave null */ }
                resolve({ status: res.statusCode, json, text: data });
            });
        });
        // `timeout` is an idle-socket timeout; add a hard overall deadline too.
        const hard = setTimeout(() => req.destroy(new Error(`daemon request timed out after ${timeoutMs} ms`)), timeoutMs);
        req.on('close', () => clearTimeout(hard));
        req.on('timeout', () => req.destroy(new Error(`daemon request timed out after ${timeoutMs} ms`)));
        req.on('error', reject);
        if (payload !== undefined) req.write(payload);
        req.end();
    });
}

/**
 * A streamed chat with the daemon (#347); chat-stream.js reads the answer. The
 * token is sent only in the Authorization header and never appears in the
 * result.
 */
function chatStream(addr, token, body, { httpImpl = http, firstMs = CHAT_TIMEOUT_MS, path = '/v1/chat/completions', ...more } = {}) {
    let target;
    try { target = parseAddr(addr); } catch (e) { return Promise.resolve({ success: false, error: e.message, content: '' }); }
    return readChat({
        ...more, firstMs, body, impl: httpImpl, to: { host: target.host, port: target.port, path },
        headers: token ? { Authorization: 'Bearer ' + token } : {}, who: 'the model on this computer',
    });
}

/** Chat timeout from the daemon's advertised ReadyWithin. */
function chatTimeoutFor(health) {
    const s = health && Number(health.ready_within_seconds);
    return Math.max(CHAT_TIMEOUT_MS, Number.isFinite(s) && s > 0 ? s * 1000 + CHAT_MARGIN_MS : 0);
}

class NodeClient {
    constructor(addr, token, opts = {}) {
        parseAddr(addr);
        this.addr = addr; this.token = token;
        this.timeoutMs = opts.timeoutMs || SHORT_TIMEOUT_MS;
        this.chatTimeoutMs = opts.chatTimeoutMs || CHAT_TIMEOUT_MS;
        this.httpImpl = opts.httpImpl;
    }
    _r(method, p, body, timeoutMs = this.timeoutMs) {
        return request(this.addr, method, p, { token: this.token, body, timeoutMs, httpImpl: this.httpImpl });
    }
    health() { return request(this.addr, 'GET', '/health', { timeoutMs: this.timeoutMs, httpImpl: this.httpImpl }); }
    gpus() { return this._r('GET', '/v1/gpus'); }
    models() { return this._r('GET', '/v1/models'); }
    // The daemon's memory check for a downloaded model, without loading it
    // (#102): { verdict, reason, needed_bytes, available_bytes, ... }.
    fit(model) { return this._r('GET', '/v1/models/fit?model=' + encodeURIComponent(model)); }
    download(url, filename, sha256, allowUnverified = false) {
        const body = { url, filename };
        if (sha256) body.sha256 = sha256;
        if (allowUnverified) body.allow_unverified = true;
        return this._r('POST', '/v1/models/download', body);
    }
    // The models that the Coordinator has for this computer (#617).
    coordinatorModels() { return this._r('GET', '/v1/models/coordinator'); }
    coordinatorDownload(filename, sha256) { return this._r('POST', '/v1/models/download', { coordinator: true, filename, sha256 }); }
    downloadStatus(id) { return this._r('GET', '/v1/models/download/' + encodeURIComponent(id)); }
    // Every download the daemon knows, also those that were interrupted, and
    // the free space on the drive with the models: { downloads, free_bytes }.
    downloads() { return this._r('GET', '/v1/models/download'); }
    downloadPause(id) { return this._r('POST', '/v1/models/download/' + encodeURIComponent(id) + '/pause'); }
    downloadResume(id) { return this._r('POST', '/v1/models/download/' + encodeURIComponent(id) + '/resume'); }
    // Takes a download off the list. An unfinished file is deleted; a model
    // that is complete stays.
    downloadRemove(id) { return this._r('DELETE', '/v1/models/download/' + encodeURIComponent(id)); }
    // Deletes a model, and stops it first when it is loaded: 409 while it is
    // answering. The time-out leaves room for the engine to end.
    deleteModel(name) { return this._r('DELETE', '/v1/models/' + encodeURIComponent(name), undefined, 30000); }
    // What the person chose for one model (#296): { model, settings, context, loaded }.
    modelSettings(name) { return this._r('GET', '/v1/model-settings/' + encodeURIComponent(name)); }
    modelSettingsSave(name, settings) { return this._r('PUT', '/v1/model-settings/' + encodeURIComponent(name), settings); }
    // Non-streaming chat; long timeout because the first call may load the model.
    chat(body) { return this._r('POST', '/v1/chat/completions', { ...body, stream: false }, this.chatTimeoutMs); }
    // Streamed chat (#347); see chatStream. The wait for the first answer is
    // the chat timeout, which allows for a model load.
    chatStream(body, opts = {}) {
        return chatStream(this.addr, this.token, body, { firstMs: this.chatTimeoutMs, httpImpl: this.httpImpl || http, ...opts });
    }
    // The same chat with tools: files, the folders that the person chose
    // (#645); documents, the ones that they added (#647); programs, the names
    // of programs with tools (#646). Between two steps the model reads what was
    // found, without a word, so a silence may last as long as the first one.
    agentStream(body, use, opts = {}) {
        return this.agentRequest(requestOf(body, use), opts);
    }
    // The same with a request that is ready (connected-tools.js).
    agentRequest(request, opts = {}) {
        return this.chatStream(request, { path: '/v1/responses', idleMs: this.chatTimeoutMs, needsEnd: true, ...opts });
    }
    agentState() { return this._r('GET', '/v1/agent'); }
    // changes: in which of them files may be changed, after asking; left out, that stays as it is.
    agentFolders(folders, changes) { return this._r('PUT', '/v1/agent', { folders, changes }); }
    // The changes that wait for the person. The NODE answers when there is something new, or after 25 s.
    questions(after) { return this._r('GET', `/v1/agent/questions?after=${after}&wait=25`, undefined, 40000); }
    questionAnswer(id, allow) { return this._r('POST', `/v1/agent/questions/${encodeURIComponent(id)}`, { allow }); }
    agentCalls() { return this._r('GET', '/v1/agent/calls'); }
    // The programs with tools (#646). To see its tools, one is started first,
    // which can take the NODE's 90 seconds and two minutes for the list.
    programs() { return this._r('GET', '/v1/agent/servers'); }
    _program(method, name, rest, body, ms) { return this._r(method, `/v1/agent/servers/${encodeURIComponent(name)}${rest}`, body, ms); }
    programPut(name, what) { return this._program('PUT', name, '', what); }
    programRemove(name) { return this._program('DELETE', name, '', undefined, 30000); }
    programCheck(name) { return this._program('POST', name, '/check', undefined, 240000); }
    programApprove(name, digest) { return this._program('POST', name, '/approve', { digest }, 240000); }
    programUse(name, what) { return this._program('PUT', name, '/use', what, 30000); }
    // The documents for the assistant (#647). file is a Buffer.
    documents() { return this._r('GET', '/v1/documents'); }
    documentAdd(name, file) { return this._r('POST', `/v1/documents?name=${encodeURIComponent(name)}`, file, 330000); } // the NODE reads for 5 minutes at most
    /** What is in a file that goes with one question (#296): { parts }. The NODE keeps nothing of it. */
    documentRead(name, file) { return this._r('POST', `/v1/documents/read?name=${encodeURIComponent(name)}`, file, 330000); }
    documentRemove(id) { return this._r('DELETE', `/v1/documents/${encodeURIComponent(id)}`, undefined, 30000); }
    documentPassage(id, number) { return this._r('GET', `/v1/documents/${encodeURIComponent(id)}/passages/${number}`); }
    meaningGet(site) { return this._r('POST', '/v1/documents/meaning', { site }, 30000); }
    meaningRemove() { return this._r('DELETE', '/v1/documents/meaning', undefined, 30000); }
    wireguardStatus() { return this._r('GET', '/v1/wireguard'); }
    wireguardInstall(cfg) { return this._r('POST', '/v1/wireguard/install', cfg, 60000); }
    wireguardAction(action) {
        if (!['start', 'stop', 'uninstall'].includes(action)) return Promise.reject(new Error('bad action'));
        return this._r('POST', '/v1/wireguard/' + action, undefined, 60000);
    }
    shutdown() { return this._r('POST', '/v1/shutdown'); }
    // Application keys for the local API (#178). keyCreate's answer holds the
    // key itself, once: callers pass it to the page and never log it.
    keysList() { return this._r('GET', '/v1/keys'); }
    keyCreate(body) { return this._r('POST', '/v1/keys', body); }
    keyRevoke(id) { return this._r('DELETE', '/v1/keys/' + encodeURIComponent(id)); }
    // The saved chats (#9): page is { before, id, limit }, where before and id
    // are those of the last one that is known.
    conversations(page) {
        const q = new URLSearchParams(Object.entries(page).filter(([, v]) => v !== undefined));
        return this._r('GET', `/v1/conversations?${q}`);
    }
    conversation(id) { return this._r('GET', '/v1/conversations/' + encodeURIComponent(id)); }
    conversationSave(id, body) { return this._r('PUT', '/v1/conversations/' + encodeURIComponent(id), body); }
    conversationDelete(id) { return this._r('DELETE', '/v1/conversations/' + encodeURIComponent(id)); }
    conversationsDelete() { return this._r('DELETE', '/v1/conversations'); }
    // The instructions that a person saved (#296): { name, text }.
    presets() { return this._r('GET', '/v1/presets'); }
    presetPut(id, what) { return this._r('PUT', '/v1/presets/' + encodeURIComponent(id), what); }
    presetDelete(id) { return this._r('DELETE', '/v1/presets/' + encodeURIComponent(id)); }
    // Stop the loaded model and free its memory; the daemon keeps running.
    unloadModel() { return this._r('POST', '/v1/models/unload'); }
    // Whether this computer can be sold, and why not (#214). Read only.
    sellingEligibility() { return this._r('GET', '/v1/selling/eligibility', undefined, 30000); }
    // The operational mode and API formats in force, and the local settings
    // (#184). PUT answers 409 when a value is looser than the organisation's.
    policyGet() { return this._r('GET', '/v1/policy'); }
    policySet(body) { return this._r('PUT', '/v1/policy', body); }
    idle(seconds, pid) { return this._r('PUT', '/v1/idle', { seconds, pid }); }
}

/** Poll /health until it answers 200 or the deadline passes. */
async function waitHealthy(addr, { timeoutMs = 15000, intervalMs = 200, httpImpl, now = Date.now, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) } = {}) {
    const deadline = now() + timeoutMs;
    let last = 'no answer';
    while (now() < deadline) {
        try {
            const r = await request(addr, 'GET', '/health', { timeoutMs: 1000, httpImpl });
            if (r.status === 200 && r.json && r.json.status === 'ok') return r.json;
            last = 'status ' + r.status;
        } catch (e) { last = e.message; }
        await sleep(intervalMs);
    }
    throw new Error('daemon did not become healthy: ' + last);
}

/**
 * Pick the token the running daemon accepts: try each candidate against
 * GET /v1/gpus until one answers 200. Solves a stale per-user token shadowing
 * a valid service token (and the reverse).
 */
async function selectToken(addr, candidates, { httpImpl } = {}) {
    for (const c of candidates) {
        try {
            const r = await request(addr, 'GET', '/v1/gpus', { token: c.token, httpImpl });
            if (r.status === 200) return c;
        } catch (_) { /* try the next */ }
    }
    const err = new Error(candidates.length
        ? 'none of the stored tokens is accepted by the daemon (if the Windows service is running, reinstall it with --grant-user for your account)'
        : 'daemon API token not found in the OS keychain');
    err.code = 'NT_TOKEN';
    throw err;
}

// ---------------------------------------------------------------------------
// Spawn
// ---------------------------------------------------------------------------

/**
 * Spawn `<bin> run --addr <addr> [extra]` and resolve with { child, addr } once
 * the daemon prints its {"event":"listening"} line. Arguments are an array.
 * If the daemon exits early, the error carries its last output (e.g.
 * "address already in use").
 */
function startDaemon({ bin, addr = DEFAULT_ADDR, extraArgs = [], spawn = childProcess.spawn, timeoutMs = 15000, onLog = () => { } } = {}) {
    if (!bin) return Promise.reject(new Error('nettrades-node binary not found'));
    return new Promise((resolve, reject) => {
        // --exit-with-parent + a stdin pipe that is never written or closed:
        // when this process ends for any reason (crash, kill -9, closed
        // AppImage), the OS closes the pipe and the daemon shuts down, stopping
        // llama-server and freeing its GPU memory (nettrades-node/parentwatch.go).
        const child = spawn(bin, ['run', '--exit-with-parent', '--addr', addr, ...extraArgs], { stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true });
        let buf = '', tail = '', settled = false;
        const finish = (fn, v) => { if (!settled) { settled = true; clearTimeout(timer); fn(v); } };
        const timer = setTimeout(() => { try { child.kill(); } catch (_) { } finish(reject, new Error('daemon did not announce itself in time')); }, timeoutMs);
        const keep = (t) => { tail = (tail + t).slice(-2000); };
        child.stdout.on('data', (c) => {
            buf += c.toString();
            let i;
            while ((i = buf.indexOf('\n')) >= 0) {
                const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
                try {
                    const ev = JSON.parse(line);
                    if (ev.event === 'listening') { finish(resolve, { child, addr: ev.addr, tokenBackend: ev.token_backend }); continue; }
                } catch (_) { /* not JSON: ordinary log text */ }
                if (line) { keep(line + '\n'); onLog(line); }
            }
        });
        child.stderr.on('data', (c) => { const t = c.toString(); keep(t); onLog(t.trimEnd()); });
        child.on('error', (e) => finish(reject, e));
        child.on('exit', (code, sig) => {
            const e = new Error(`daemon exited early (code ${code}, signal ${sig}): ${tail.trim().split('\n').pop() || ''}`);
            e.addrInUse = /address already in use|only one usage of each socket address/i.test(tail);
            finish(reject, e);
        });
    });
}

/**
 * Make sure a daemon is running and return a client that is authenticated
 * against it: { client, child, addr, tokenSource, health }.
 *  1. Probe /health for `probeMs` (an installed service may still be
 *     starting at login) and reuse it if it answers.
 *  2. Otherwise spawn one. If that fails because the port is taken (a
 *     service won the race), probe again and reuse.
 *  3. Choose the token the daemon accepts (selectToken).
 */
async function ensureDaemon({ bin = daemonBinary(), addr = DEFAULT_ADDR, tokenOpts = {}, spawnOpts = {}, httpImpl, probeMs = 4000 } = {}) {
    let child = null, boundAddr = addr, health;
    try {
        health = await waitHealthy(addr, { timeoutMs: probeMs, intervalMs: 250, httpImpl });
    } catch (_) {
        try {
            const started = await startDaemon({ bin, addr, ...spawnOpts });
            child = started.child; boundAddr = started.addr;
            health = await waitHealthy(boundAddr, { httpImpl });
        } catch (e) {
            if (!e.addrInUse) throw e;
            health = await waitHealthy(addr, { timeoutMs: 3000, intervalMs: 250, httpImpl });
        }
    }
    const candidates = readTokenCandidates({ ...tokenOpts, preferService: !child && health && health.service === true });
    const chosen = await selectToken(boundAddr, candidates, { httpImpl });
    const client = new NodeClient(boundAddr, chosen.token, { chatTimeoutMs: chatTimeoutFor(health), httpImpl });
    return { client, child, addr: boundAddr, tokenSource: chosen.source, health };
}

// ---------------------------------------------------------------------------
// Service installation
// ---------------------------------------------------------------------------

/** Quote one argument for a Windows command line (CommandLineToArgvW rules). */
function winQuoteArg(a) {
    a = String(a);
    if (a !== '' && !/[\s"]/.test(a)) return a;
    let out = '"', bs = 0;
    for (const ch of a) {
        if (ch === '\\') { bs++; continue; }
        if (ch === '"') { out += '\\'.repeat(bs * 2 + 1) + '"'; bs = 0; continue; }
        out += '\\'.repeat(bs) + ch; bs = 0;
    }
    return out + '\\'.repeat(bs * 2) + '"';
}

// Constant elevation script; the executable and the pre-quoted argument line
// arrive through the environment.
const ELEVATE_SCRIPT =
    '$p=Start-Process -FilePath $env:NT_EXE -ArgumentList $env:NT_ARGLINE -Verb RunAs -Wait -PassThru -WindowStyle Hidden;' +
    'exit $p.ExitCode';

const USER_RE = /^[A-Za-z0-9._ -]{1,64}$/;

/**
 * Register the daemon as an OS service ("Install service"). Linux and macOS
 * install a per-user unit (no elevation). Windows installs a machine service
 * and needs an elevation prompt; the current user is granted read access to
 * the service token so this Launcher can still authenticate.
 * Returns { code, output }.
 */
function installService({ bin = daemonBinary(), platform = process.platform, env = process.env,
    user = os.userInfo().username, run = runCapture } = {}) {
    if (!bin) return Promise.reject(new Error('nettrades-node binary not found'));
    if (platform !== 'win32') return run(bin, ['install']);
    const domain = env.USERDOMAIN || '';
    if (!USER_RE.test(user) || (domain && !USER_RE.test(domain))) {
        return Promise.reject(new Error('unexpected Windows user name'));
    }
    const grant = domain ? `${domain}\\${user}` : user;
    const argLine = ['install', '--grant-user', grant].map(winQuoteArg).join(' ');
    return run('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', ELEVATE_SCRIPT],
        { env: { ...env, NT_EXE: bin, NT_ARGLINE: argLine } });
}

function runCapture(cmd, args, opts = {}) {
    return new Promise((resolve) => {
        const p = childProcess.spawn(cmd, args, { windowsHide: true, ...opts });
        let output = '';
        p.stdout && p.stdout.on('data', (c) => { output += c; });
        p.stderr && p.stderr.on('data', (c) => { output += c; });
        p.on('error', (e) => resolve({ code: -1, output: e.message }));
        p.on('close', (code) => resolve({ code, output: output.slice(-4000) }));
    });
}

module.exports = {
    DEFAULT_ADDR, KEYCHAIN_SERVICE, KEYCHAIN_ACCOUNT, DPAPI_SCRIPT, ELEVATE_SCRIPT,
    SHORT_TIMEOUT_MS, CHAT_TIMEOUT_MS, STREAM_IDLE_MS, STREAM_MAX_BYTES,
    daemonBinary, bundledVersion, serviceUpdateAvailable, parseAddr, tokenLocations, readTokenCandidates, readToken, request,
    chatTimeoutFor, chatStream, NodeClient, waitHealthy, selectToken, startDaemon, ensureDaemon,
    winQuoteArg, installService,
};
