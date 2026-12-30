// =============================================================================
// FILE: launcher/main/node.js
// PURPOSE:
//   The NODE's program on this computer (issue #70, ADR-030): starting and
//   stopping it, and the one way to ask it something. The page never sees
//   its token.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { app } = require('electron');
const nodeDaemon = require('../node-daemon');
const { registerSafe, logInfo } = require('./context');

// NETTRADES Node daemon (issue #70, ADR-030)
//
// The Launcher spawns the Go daemon; the daemon spawns llama-server. The
// renderer never sees the API token: every call goes through these handlers,
// which hold the NodeClient in the main process. See node-daemon.js.
// WireGuard (formerly the netsvc named pipe) is part of the same API.

let nodeHandle = null; // { client, child, addr, tokenSource, health } once the daemon is up

let nodeStarting = null;

let nodeQuitting = false;

const whenItRuns = []; // called with each program that is found or started

let nodeLastError = null; // shown in the dashboard, not only in the log

function startNodeDaemon() {
    if (nodeHandle) return Promise.resolve(nodeHandle);
    if (nodeStarting) return nodeStarting;
    const bin = nodeDaemon.daemonBinary({ resourcesPath: process.resourcesPath });
    nodeStarting = nodeDaemon.ensureDaemon({
        bin,
        spawnOpts: { onLog: (l) => logInfo(`[node] ${l}`) },
    }).then((h) => {
        nodeHandle = h;
        nodeLastError = null;
        logInfo(`Node daemon ready on ${h.addr} (${h.child ? 'spawned by Launcher' : 'already running'}, token from ${h.tokenSource})`);
        if (h.child) h.child.on('exit', () => { nodeHandle = null; });
        for (const f of whenItRuns) f(() => nodeHandle === h);
        return h;
    }).catch((e) => {
        nodeLastError = e.message;
        throw e;
    }).finally(() => { nodeStarting = null; });
    return nodeStarting;
}

async function stopNodeDaemon() {
    const h = nodeHandle;
    nodeHandle = null;
    // Only stop a daemon this Launcher started; an installed OS service keeps running.
    if (!h || !h.child) return;
    const exited = new Promise((resolve) => h.child.once('exit', resolve));
    try { await h.client.shutdown(); } catch (_) { /* fall through to kill */ }
    const t = setTimeout(() => { try { h.child.kill(); } catch (_) { } }, 30000);
    await exited;
    clearTimeout(t);
}

async function nodeCall(fn) {
    try {
        const h = await startNodeDaemon();
        const r = await fn(h.client);
        if (r.status === 401) {
            // The token changed (service reinstalled, keychain reset): re-select once.
            nodeHandle = null;
            const h2 = await startNodeDaemon();
            const r2 = await fn(h2.client);
            return { success: r2.status >= 200 && r2.status < 300, status: r2.status, data: r2.json };
        }
        return { success: r.status >= 200 && r.status < 300, status: r.status, data: r.json };
    } catch (e) {
        return { success: false, error: e.message };
    }
}

/** The daemon's answer with its reason as error, when it refused. */
function withNodeError(r) {
    return r.success || r.error ? r : { ...r, error: nodeErrorMessage(r) };
}

function nodeErrorMessage(r) {
    const e = r && r.data && r.data.error;
    if (e && typeof e.message === 'string' && e.message) return e.message;
    if (typeof e === 'string' && e) return e;
    return `HTTP ${r && r.status}`;
}

let nodeChatsInFlight = 0;

const nodeDownloadIds = new Set();

// Records a NODE download the Launcher started, so an automatic update
// waits for it (ADR-041). Every handler that calls the daemon's download
// passes its answer through here (test/download-holds-update.test.js).
function trackNodeDownload(r) {
    if (r && r.success && r.data && typeof r.data.id === 'string') nodeDownloadIds.add(r.data.id);
    return r;
}

// A chat or a model download the daemon is still running.
async function nodeBusy() {
    if (nodeChatsInFlight > 0) return true;
    if (!nodeHandle) return false; // no daemon: nothing can be running
    for (const id of [...nodeDownloadIds]) {
        const r = await nodeCall((c) => c.downloadStatus(id));
        if (r.success && r.data && r.data.state === 'running') return true;
        nodeDownloadIds.delete(id); // done, failed or unknown
    }
    return false;
}

// Status for the dashboard: never throws, always says why when it is down.
registerSafe('node-status', async () => {
    const r = await nodeCall((c) => c.health());
    const h = nodeHandle;
    const tokenBackend = r.data && r.data.token_backend;
    return {
        ...r,
        error: r.error || nodeLastError || undefined,
        spawnedByLauncher: !!(h && h.child),
        service: !!(r.data && r.data.service),
        tokenSource: h ? h.tokenSource : undefined,
        address: r.success && h ? h.addr : undefined, // where programs on this computer reach it
        // The installed service is a different version from the bundle this
        // Launcher ships (e.g. after a Launcher auto-update): offer "Update".
        updateAvailable: nodeDaemon.serviceUpdateAvailable(r.data,
            nodeDaemon.bundledVersion(nodeDaemon.daemonBinary({ resourcesPath: process.resourcesPath }))),
        // A plaintext token outside service mode means no keychain was found.
        tokenWarning: tokenBackend === 'file' && !(r.data && r.data.service)
            ? 'No OS keychain was available, so the Node API token is stored in a private file (mode 0600). Install a keyring (e.g. gnome-keyring) for stronger protection.'
            : undefined,
    };
});

// "Install service": run the Node at login/boot without the Launcher.
// Linux/macOS: per-user unit, no prompt. Windows: one UAC prompt.
registerSafe('node-install-service', async () => {
    try {
        // A daemon this Launcher spawned holds the port; stop it so the
        // service can take over.
        await stopNodeDaemon();
        const bin = nodeDaemon.daemonBinary({ resourcesPath: process.resourcesPath });
        const r = await nodeDaemon.installService({ bin });
        logInfo(`[node] install service exited ${r.code}: ${r.output.trim()}`);
        nodeHandle = null;
        const st = await nodeCall((c) => c.health());
        return { success: r.code === 0 && st.success, code: r.code, output: r.output, error: r.code === 0 ? st.error : r.output.trim() };
    } catch (e) {
        return { success: false, error: e.message };
    }
});

app.on('before-quit', (e) => {
    if (nodeQuitting || !nodeHandle || !nodeHandle.child) return;
    nodeQuitting = true;
    e.preventDefault();
    stopNodeDaemon().finally(() => app.quit());
});

// For the other parts, which can't change these values from outside.
/** Stops the program for good: the Launcher ends, or an update replaces it. */
function stopForGood() {
    nodeQuitting = true;
    return stopNodeDaemon();
}
/** Its token was refused: the next request finds the program again. */
const forgetDaemon = () => { nodeHandle = null; };
/** f(alive) is called each time the program is found or started; alive() is true until it is another one, or gone. */
const onDaemon = (f) => { whenItRuns.push(f); };
const daemonRunning = () => nodeHandle !== null;
const chatBegan = () => { nodeChatsInFlight += 1; }; // an update waits until it has ended
const chatEnded = () => { nodeChatsInFlight -= 1; };

module.exports = { startNodeDaemon, stopForGood, forgetDaemon, onDaemon, daemonRunning, nodeCall, withNodeError, nodeErrorMessage, trackNodeDownload, nodeBusy, chatBegan, chatEnded };
