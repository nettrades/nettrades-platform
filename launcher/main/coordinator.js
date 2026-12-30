// =============================================================================
// FILE: launcher/main/coordinator.js
// PURPOSE:
//   What the Launcher asks its Coordinator: the computers that joined, the
//   cluster, where questions are answered, the operational mode, and a chat.
//   The service key stays here; the page gets only the answers.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const os = require('os');
const crypto = require('crypto');
const { dialog } = require('electron');
const modeControl = require('../mode-control');
const clusterControl = require('../cluster-control');
const coordinatorApi = require('../coordinator-api');
const platformNodes = require('../platform-nodes');
const { getWindow, registerSafe, logInfo } = require('./context');
const { readEnvFile } = require('./coordinator-host');
const { loadHubConfig } = require('./server-address');
const { nodeCall } = require('./node');
const signIn = require('./sign-in');
const { readGpus } = require('./computer');

// What the Coordinator says about its cluster (Computers, Cluster), its AI
// Router (Where answers come from), its computers and its operational mode, and
// the requests of the organisation's panels.

// Where the Coordinator answers: from Settings, or on this computer.
function getLangGraphUrl() {
    const hub = loadHubConfig();
    return (hub.langgraph_url || 'http://localhost:8000').replace(/\/+$/, '');
}

// Its key, where this Launcher runs from the Coordinator's own folder.
function getLangGraphApiKey() {
    return readEnvFile().LANGGRAPH_API_KEY || '';
}

// The Coordinator, and who asks it: the person who is signed in (sign-in.js),
// with their own roles, or a Launcher that runs from the Coordinator's folder,
// with its key.
function coordinatorDeps() {
    const session = signIn.current();
    return session ? { fetch, baseUrl: session.base, session, confirm: signIn.confirm } : keyDeps();
}

function keyDeps() {
    let person = '';
    try { person = os.userInfo().username; } catch (_) { /* an account without a name */ }
    return { fetch, baseUrl: getLangGraphUrl(), apiKey: getLangGraphApiKey(), person };
}

// What the AI Router decided last. limit: how many of its decisions.
async function routingEvents(limit) {
    const n = Number.isInteger(limit) && limit > 0 && limit <= 1000 ? limit : 100;
    const r = await coordinatorApi.call(coordinatorDeps(), 'GET', `/routing/events?limit=${n}`);
    return r.ok ? { success: true, events: (r.data && r.data.events) || [] } : { success: false, error: r.error, events: [] };
}
registerSafe('get-routing-events', (_evt, limit) => routingEvents(limit));

registerSafe('get-active-track', async () => {
    const r = await routingEvents(1);
    const event = r.events.at(-1) || null;
    return r.success ? { success: true, track: event && event.track, event } : r;
});

// The RPC cluster (#480, cluster-control.js)
registerSafe('get-cluster-state', async () => clusterControl.readCluster(coordinatorDeps()));

registerSafe('switch-cluster', async (_evt, cluster) => clusterControl.switchCluster(coordinatorDeps(), cluster));

// The operational mode, for the three buttons of the page (#428,
// mode-control.js): the organisation's when this Launcher administers a
// Coordinator, otherwise this computer's. The question before a looser mode
// is a dialog of this process, so nothing in the page can answer it.
function modeDeps() {
    return {
        coordinator: coordinatorDeps(),
        node: { policyGet: () => nodeCall((c) => c.policyGet()), policySet: (body) => nodeCall((c) => c.policySet(body)) },
        ask: async (q) => {
            const { response } = await dialog.showMessageBox(getWindow() || undefined, {
                type: 'question', title: 'NETTRADES Launcher', message: q.title, detail: q.lines.join('\n\n'),
                buttons: [q.no, q.yes], defaultId: 0, cancelId: 0, noLink: true,
            });
            return response === 1;
        },
        log: logInfo,
    };
}

registerSafe('operational-mode-get', async () => modeControl.readMode(modeDeps()));

registerSafe('operational-mode-set', async (_, req) => modeControl.changeMode(modeDeps(), req));

// Which model answers in the organisation (#445, model-rule.js).
registerSafe('coordinator-request', async (_, req) => coordinatorApi.passOn(coordinatorDeps(), req));

registerSafe('get-platform-gpus', async () => {
    const result = { local: [], nodes: [], errors: [] };

    const own = await readGpus();
    result.local = own.gpus;
    if (own.error) result.errors.push(own.error);

    // ---- The computers that have joined the Coordinator ----
    const joined = await platformNodes.readNodes(coordinatorDeps());
    result.nodes = joined.nodes;
    if (joined.error) result.errors.push(joined.error);

    return { success: true, data: result };
});

// CHAT INVOCATION (NEW 2026-10-22)
// Real POST to LangGraph /invoke. Replaces the mock proxyCreateJob /
// proxyGetJob for chat purposes. Preserves the thread_id across messages so
// the supervisor's session affinity works (RPC cluster stays pinned across
// turns, which is what makes Claim 2 a distributed session rather than one
// isolated request).
//
// Returns:
//   { success: true, data: {...}, status: 200, thread_id, active_track }
//   { success: false, status: 503, retryAfter: 30, error: "..." }   (ClusterRecovering)
//   { success: false, status: 401, error: "Invalid API key" }
//   { success: false, status: 500, error: "..." }

registerSafe('chat-invoke', async (_evt, opts) => {
    const { messages, threadId, modelOverride } = opts || {};
    if (!Array.isArray(messages) || messages.length === 0) {
        return { success: false, status: 400, error: 'messages is required' };
    }

    const env = readEnvFile();
    const langgraphUrl = (loadHubConfig().langgraph_url || 'http://localhost:8000')
        .replace(/\/+$/, '');
    const apiKey = env.LANGGRAPH_API_KEY || '';

    const tid = threadId || crypto.randomUUID();

    // The supervisor expects state in `input`. It reads state["messages"]
    // to extract the last user message. It also reads state["thread_id"]
    // which /invoke sets from config.configurable.thread_id.
    const payload = {
        input: {
            messages: messages.map(m => ({ role: m.role, content: m.content })),
        },
        config: {
            configurable: { thread_id: tid },
        },
    };
    if (modelOverride) {
        payload.input.model_override = modelOverride;
    }

    try {
        const resp = await fetch(`${langgraphUrl}/invoke`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-API-Key': apiKey,
            },
            body: JSON.stringify(payload),
        });

        // 503 = ClusterRecovering — the supervisor raised it because the
        // pinned RPC cluster is unreachable and no fallback is permitted.
        // Return Retry-After so the UI can show a countdown.
        if (resp.status === 503) {
            let detail = 'The inference cluster is recovering. Please retry.';
            try {
                const body = await resp.json();
                if (body.detail) detail = body.detail;
            } catch {}
            const retryAfter = parseInt(resp.headers.get('Retry-After') || '30', 10);
            return {
                success: false,
                status: 503,
                retryAfter,
                thread_id: tid,
                error: detail,
            };
        }

        if (!resp.ok) {
            let detail = `HTTP ${resp.status}`;
            try {
                const body = await resp.json();
                if (body.detail) detail = body.detail;
                else if (body.error) detail = body.error;
            } catch {
                try { detail = (await resp.text()).slice(0, 300); } catch {}
            }
            return { success: false, status: resp.status, error: detail, thread_id: tid };
        }

        const data = await resp.json();

        // Extract the response text and the routing decision.
        // LangGraph returns: { intent, messages, analysis, inference_track, ... }
        const reply = data.analysis || '(empty response)';
        const activeTrack = data.inference_track || null;

        return {
            success: true,
            status: 200,
            data,
            reply,
            thread_id: tid,
            intent: data.intent || null,
            active_track: activeTrack,
            route_source: data.route_source || null,
        };
    } catch (e) {
        // Network error — LangGraph container down or network blocked.
        return {
            success: false,
            status: 0,
            error: `Cannot reach LangGraph at ${langgraphUrl}: ${e.message}`,
            thread_id: tid,
        };
    }
});

module.exports = { coordinatorDeps, keyDeps };
