// =============================================================================
// FILE: launcher/main/node-chat.js
// PURPOSE:
//   A chat with the model on this computer, written as it arrives (#347).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { registerSafe, logInfo } = require('./context');
const { startNodeDaemon, forgetDaemon, chatBegan, chatEnded } = require('./node');
const { nodeAdmissionGate } = require('./node-models');

// Streamed chat with the model on this computer (#347). The page names the
// stream with an id it made (a UUID); text comes back as 'node-chat-text'
// events { id, text, reasoning } to the window that asked (reasoning is a
// reasoning model's thinking, shown apart from the answer), batched every
// CHAT_TEXT_BATCH_MS so a fast model cannot flood the IPC channel. The
// handler resolves with the whole answer when the stream ends, and
// 'node-chat-stop' ends it early (Stop), which closes the request so the
// daemon and llama-server stop generating. The daemon token stays in this
// process; the page sends only the chat body and gets only text.
const CHAT_STREAM_ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

const CHAT_TEXT_BATCH_MS = 40;

const nodeChatStreams = new Map(); // `${webContents id}:${stream id}` -> AbortController

registerSafe('node-chat-stream', async (event, id, body) => {
    if (typeof id !== 'string' || !CHAT_STREAM_ID_RE.test(id)) return { success: false, error: 'invalid stream id' };
    if (!body || typeof body !== 'object' || Array.isArray(body)) return { success: false, error: 'chat body must be an object' };
    // A chat naming a model the daemon has not loaded makes it load that
    // model: the VRAM admission check first, as for node-chat (#28).
    if (typeof body.model === 'string' && body.model) {
        const refused = await nodeAdmissionGate(body.model);
        if (refused) return refused;
    }
    const sender = event.sender;
    const key = `${sender.id}:${id}`;
    if (nodeChatStreams.has(key)) return { success: false, error: 'a stream with this id is already running' };
    const ac = new AbortController();
    nodeChatStreams.set(key, ac);
    // A window that closes or reloads mid-answer stops its stream.
    // (Electron 45 passes did-start-navigation one event with isMainFrame
    // and isSameDocument: only a real reload or navigation of the page
    // counts, never an in-page one or a sub-frame.)
    const onGone = () => ac.abort();
    const onNavigate = (e) => { if (!e || (e.isMainFrame !== false && !e.isSameDocument)) ac.abort(); };
    sender.once('destroyed', onGone);
    sender.once('render-process-gone', onGone);
    sender.on('did-start-navigation', onNavigate);

    let pending = '';
    let pendingThink = '';
    let batch = null;
    let sent = false;
    const flush = () => {
        batch = null;
        if ((pending || pendingThink) && !sender.isDestroyed()) {
            sender.send('node-chat-text', { id, text: pending, reasoning: pendingThink });
            sent = true;
        }
        pending = '';
        pendingThink = '';
    };
    const later = () => { if (!batch) batch = setTimeout(flush, CHAT_TEXT_BATCH_MS); };
    const onText = (t) => { pending += t; later(); };
    const onReasoning = (t) => { pendingThink += t; later(); };

    chatBegan(); // an automatic update never restarts mid-answer
    try {
        let r;
        try {
            const h = await startNodeDaemon();
            r = await h.client.chatStream(body, { signal: ac.signal, onText, onReasoning });
            if (r.status === 401 && !sent && !r.content) {
                // The token changed (service reinstalled, keychain reset):
                // choose it again once, as nodeCall does.
                forgetDaemon();
                const h2 = await startNodeDaemon();
                r = await h2.client.chatStream(body, { signal: ac.signal, onText, onReasoning });
            }
        } catch (e) {
            r = { success: false, error: e.message, content: '' };
        }
        clearTimeout(batch);
        flush();
        if (r.stopped) logInfo(`[node] chat stopped by the user after ${r.content.length} characters`);
        else if (!r.success) logInfo(`[node] streamed chat failed: ${String(r.error).slice(0, 200)}`);
        return r;
    } finally {
        chatEnded();
        nodeChatStreams.delete(key);
        sender.removeListener('destroyed', onGone);
        sender.removeListener('render-process-gone', onGone);
        sender.removeListener('did-start-navigation', onNavigate);
    }
});

registerSafe('node-chat-stop', async (event, id) => {
    if (typeof id !== 'string' || !CHAT_STREAM_ID_RE.test(id)) return { success: false, error: 'invalid stream id' };
    const ac = nodeChatStreams.get(`${event.sender.id}:${id}`);
    if (!ac) return { success: false, error: 'no such stream' };
    ac.abort();
    return { success: true };
});
