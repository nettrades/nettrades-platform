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
// A streamed answer (#347) that sends nothing for this long has stalled.
const STREAM_IDLE_MS = 60000;
// The most text one streamed answer may hold: far above any real answer,
// low enough that a runaway stream cannot exhaust the Launcher's memory.
const STREAM_MAX_BYTES = 8 * 1024 * 1024;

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
        const payload = body === undefined ? undefined : JSON.stringify(body);
        const headers = {};
        if (token) headers.Authorization = 'Bearer ' + token;
        if (payload !== undefined) {
            headers['Content-Type'] = 'application/json';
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
 * A streamed chat (#347): POST /v1/chat/completions with stream:true, and
 * read the daemon's Server-Sent Events as they arrive. The daemon forwards
 * llama-server's stream unchanged: each event is `data: <chunk JSON>`, an
 * OpenAI chat.completion.chunk whose choices[0].delta.content is the next
 * piece of text, and the stream ends with `data: [DONE]`.
 *
 *   onText(piece)  called for each piece of text, in order
 *   onReasoning(piece)  called for each piece of a reasoning model's
 *                  thinking (llama-server sends it as
 *                  delta.reasoning_content, apart from the answer)
 *   signal         an AbortSignal: aborting ends the request (Stop), so the
 *                  daemon and llama-server stop generating
 *   firstMs        the wait for the response headers; allows for a model
 *                  load (default: the client's chat timeout)
 *   idleMs         the longest silence once the stream has started
 *   maxBytes       the most text kept, thinking and answer together;
 *                  more fails the answer
 *
 * Resolves (never rejects) with { success, content, reasoning, finishReason }
 * or { success:false, error, status?, stopped?, content, reasoning }:
 * content (and reasoning) are always the text received so far, so a stopped or failed answer can still be
 * shown. Lines that are not `data:` (comments, keep-alives, other events)
 * and data that is not JSON are skipped. The token is sent only in the
 * Authorization header and never appears in the result.
 */
function chatStream(addr, token, body, { onText = () => {}, onReasoning = () => {}, signal, firstMs = CHAT_TIMEOUT_MS, idleMs = STREAM_IDLE_MS,
    maxBytes = STREAM_MAX_BYTES, httpImpl = http } = {}) {
    return new Promise((resolve) => {
        let target;
        try { target = parseAddr(addr); } catch (e) { resolve({ success: false, error: e.message, content: '' }); return; }
        const payload = JSON.stringify({ ...body, stream: true });
        const headers = {
            'Content-Type': 'application/json',
            'Content-Length': Buffer.byteLength(payload),
            Accept: 'text/event-stream',
        };
        if (token) headers.Authorization = 'Bearer ' + token;

        let content = '';
        let reasoning = '';
        let kept = 0; // bytes of content + reasoning
        let finishReason = null;
        let speed; // how fast the answer was written, from the last piece
        let settled = false;
        let timer = null;
        let req = null;
        const finish = (r) => {
            if (settled) return;
            settled = true;
            clearTimeout(timer);
            if (signal) signal.removeEventListener('abort', onAbort);
            if (req) req.destroy();
            resolve({ ...r, content, reasoning });
        };
        const arm = (ms, why) => {
            clearTimeout(timer);
            timer = setTimeout(() => finish({ success: false, error: why }), ms);
        };
        const onAbort = () => finish({ success: false, stopped: true, error: 'stopped' });
        if (signal) {
            if (signal.aborted) { finish({ success: false, stopped: true, error: 'stopped' }); return; }
            signal.addEventListener('abort', onAbort);
        }

        // One SSE event's data line. Returns false when the stream is over.
        const onData = (data) => {
            if (data === '[DONE]') { finish({ success: true, finishReason, speed }); return false; }
            let j;
            try { j = JSON.parse(data); } catch (_) { return true; }
            if (j && j.error) {
                const m = typeof j.error === 'string' ? j.error : j.error.message;
                finish({ success: false, error: typeof m === 'string' && m ? m : 'the model stopped with an error' });
                return false;
            }
            const t = j && j.timings;
            if (t && t.predicted_n > 1 && Number.isFinite(t.predicted_per_second)) speed = { tokens: t.predicted_n, perSecond: t.predicted_per_second };
            const choice = j && Array.isArray(j.choices) ? j.choices[0] : null;
            if (!choice) return true;
            if (choice.finish_reason) finishReason = choice.finish_reason;
            const d = choice.delta || {};
            const think = typeof d.reasoning_content === 'string' ? d.reasoning_content : '';
            const piece = typeof d.content === 'string' ? d.content : '';
            if (!think && !piece) return true;
            const more = Buffer.byteLength(think) + Buffer.byteLength(piece);
            if (kept + more > maxBytes) {
                finish({ success: false, error: 'the answer is too long: stopped at ' + Math.round(maxBytes / 1048576) + ' MiB' });
                return false;
            }
            kept += more;
            // A page that went away must not break the stream.
            if (think) { reasoning += think; try { onReasoning(think); } catch (_) { /* ignore */ } }
            if (piece) { content += piece; try { onText(piece); } catch (_) { /* ignore */ } }
            return true;
        };

        arm(firstMs, 'the model on this computer did not start answering within ' + Math.round(firstMs / 1000) + ' s');
        req = httpImpl.request({ host: target.host, port: target.port, method: 'POST', path: '/v1/chat/completions', headers, agent: false }, (res) => {
            res.setEncoding('utf8');
            if (res.statusCode !== 200) {
                // A refusal or an error is a JSON body, not a stream.
                let text = '';
                res.on('data', (c) => { if (text.length < 65536) text += c; });
                res.on('end', () => {
                    let msg = 'HTTP ' + res.statusCode;
                    try {
                        const j = JSON.parse(text);
                        const m = j && j.error ? (typeof j.error === 'string' ? j.error : j.error.message) : null;
                        if (typeof m === 'string' && m) msg = m;
                    } catch (_) { /* keep HTTP <status> */ }
                    finish({ success: false, status: res.statusCode, error: msg });
                });
                return;
            }
            // Until the first data arrives the first-answer timer keeps
            // running: a long prompt can take a while before the first
            // token. After that, a silence longer than idleMs is a stall.
            const idleWhy = 'the model on this computer stopped sending for ' + Math.round(idleMs / 1000) + ' s';
            let buf = '';
            res.on('data', (c) => {
                if (settled) return;
                arm(idleMs, idleWhy);
                buf += c;
                // A line may arrive split across reads: handle whole lines only.
                let nl;
                while (!settled && (nl = buf.indexOf('\n')) >= 0) {
                    const line = buf.slice(0, nl).replace(/\r$/, '');
                    buf = buf.slice(nl + 1);
                    if (line.startsWith('data:') && !onData(line.slice(5).trim())) return;
                }
                if (buf.length > 1048576) finish({ success: false, error: 'the daemon sent a line over 1 MiB' });
            });
            res.on('end', () => {
                if (!settled && buf.startsWith('data:')) onData(buf.slice(5).trim());
                // No [DONE]: the text that arrived is the answer.
                finish({ success: true, finishReason, speed });
            });
            res.on('error', (e) => finish({ success: false, error: e.message }));
        });
        req.on('error', (e) => finish({ success: false, error: e.message }));
        req.end(payload);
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
    // Non-streaming chat; long timeout because the first call may load the model.
    chat(body) { return this._r('POST', '/v1/chat/completions', { ...body, stream: false }, this.chatTimeoutMs); }
    // Streamed chat (#347); see chatStream. The wait for the first answer is
    // the chat timeout, which allows for a model load.
    chatStream(body, opts = {}) {
        return chatStream(this.addr, this.token, body, { firstMs: this.chatTimeoutMs, httpImpl: this.httpImpl || http, ...opts });
    }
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
    // Stop the loaded model and free its memory; the daemon keeps running.
    unloadModel() { return this._r('POST', '/v1/models/unload'); }
    // Whether this computer can be sold, and why not (#214). Read only.
    sellingEligibility() { return this._r('GET', '/v1/selling/eligibility', undefined, 30000); }
    // The operational mode and API formats in force, and the local settings
    // (#184). PUT answers 409 when a value is looser than the organisation's.
    policyGet() { return this._r('GET', '/v1/policy'); }
    policySet(body) { return this._r('PUT', '/v1/policy', body); }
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
