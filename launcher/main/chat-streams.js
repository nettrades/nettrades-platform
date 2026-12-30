// =============================================================================
// FILE: launcher/main/chat-streams.js
// PURPOSE:
//   The answers that are being written, from the model on this computer
//   (node-chat.js) and from the Coordinator (coordinator-chat.js), on their
//   way to the page.
//
//   The page names a stream with an id it made (a UUID). Text comes back as
//   'chat-text' events { id, text, reasoning } to the window that asked
//   (reasoning is a reasoning model's thinking, shown apart from the answer),
//   and step what the assistant looked at (agent-view.js); text comes
//   together every TEXT_BATCH_MS, so a fast model cannot flood the page. The
//   request resolves with the whole answer when the stream ends, and
//   'chat-stop' ends it early (Stop), which closes the request, so the model
//   stops writing. Keys and tokens stay in this process.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { registerSafe } = require('./context');

const STREAM_ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const TEXT_BATCH_MS = 40;

const streams = new Map(); // `${webContents id}:${stream id}` -> AbortController

/**
 * Writes one answer to the page. ask({ signal, onText, onReasoning, onStep, began })
 * gives the answer, as chat-stream.js does; began() says whether the page has
 * some of it already.
 */
async function streamTo(sender, id, ask) {
    if (typeof id !== 'string' || !STREAM_ID_RE.test(id)) return { success: false, error: 'invalid stream id' };
    const key = `${sender.id}:${id}`;
    if (streams.has(key)) return { success: false, error: 'a stream with this id is already running' };
    const ac = new AbortController();
    streams.set(key, ac);
    // A window that closes or reloads mid-answer stops its stream.
    // (Electron 45 passes did-start-navigation one event with isMainFrame
    // and isSameDocument: only a real reload or navigation of the page
    // counts, never an in-page one or a sub-frame.)
    const onGone = () => ac.abort();
    const onNavigate = (e) => { if (!e || (e.isMainFrame !== false && !e.isSameDocument)) ac.abort(); };
    sender.once('destroyed', onGone);
    sender.once('render-process-gone', onGone);
    sender.on('did-start-navigation', onNavigate);

    let text = '';
    let reasoning = '';
    let batch = null;
    let sent = false;
    const flush = () => {
        batch = null;
        if ((text || reasoning) && !sender.isDestroyed()) {
            sender.send('chat-text', { id, text, reasoning });
            sent = true;
        }
        text = '';
        reasoning = '';
    };
    const later = () => { if (!batch) batch = setTimeout(flush, TEXT_BATCH_MS); };
    try {
        let r;
        try {
            r = await ask({
                signal: ac.signal, began: () => sent,
                onText: (t) => { text += t; later(); },
                onReasoning: (t) => { reasoning += t; later(); },
                onStep: (step) => { clearTimeout(batch); flush(); if (!sender.isDestroyed()) sender.send('chat-text', { id, step }); sent = true; },
            });
        } catch (e) {
            r = { success: false, error: e.message, content: '' };
        }
        clearTimeout(batch);
        flush();
        return r;
    } finally {
        streams.delete(key);
        sender.removeListener('destroyed', onGone);
        sender.removeListener('render-process-gone', onGone);
        sender.removeListener('did-start-navigation', onNavigate);
    }
}

registerSafe('chat-stop', async (event, id) => {
    if (typeof id !== 'string' || !STREAM_ID_RE.test(id)) return { success: false, error: 'invalid stream id' };
    const ac = streams.get(`${event.sender.id}:${id}`);
    if (!ac) return { success: false, error: 'no such stream' };
    ac.abort();
    return { success: true };
});

module.exports = { streamTo };
