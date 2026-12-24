// =============================================================================
// FILE: launcher/test-e2e/chat-stream-stub-preload.js
// PURPOSE:
//   Preload for the streamed chat test (chat-stream.js, #347). Like
//   csp-stub-preload.js it exposes every method of the real preload as an
//   empty success. It replaces the chat's methods with fakes that answer
//   like the main process:
//     - nodeModelAdmission lists one model on this computer;
//     - nodeChatStream sends its text as 'node-chat-text' events, one piece
//       every 150 ms, and resolves with the whole answer. Call n uses
//       NT_TEST_STREAMS[n] when given (a piece { r } is thinking), else
//       NT_TEST_PIECES;
//     - nodeChatStop ends the stream, which then resolves as stopped with
//       the text so far.
//   Every call is recorded, so the test can check what the page sent.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');

const PIECES = JSON.parse(process.env.NT_TEST_PIECES || '[]');
const STREAMS = JSON.parse(process.env.NT_TEST_STREAMS || '[]');
let callNo = 0;
const calls = [];
const record = (name, args) => calls.push({ name, args: JSON.parse(JSON.stringify(args)) });
const listeners = new Set();
const streams = new Map(); // id -> { stop() }

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;

api.nodeModelAdmission = () => Promise.resolve({ success: true, loaded: 'small.gguf', models: [{ id: 'small.gguf', badge: 'green' }] });
api.onNodeChatText = (cb) => { listeners.add(cb); return () => listeners.delete(cb); };
api.nodeChatStream = (id, body) => {
    record('nodeChatStream', [id, body]);
    const pieces = STREAMS[callNo] || PIECES;
    callNo += 1;
    return new Promise((resolve) => {
        let sent = '';
        let thought = '';
        let i = 0;
        const timer = setInterval(() => {
            if (i >= pieces.length) {
                clearInterval(timer); streams.delete(id);
                resolve({ success: true, content: sent, reasoning: thought, finishReason: 'stop' });
                return;
            }
            const p = pieces[i];
            const text = typeof p === 'string' ? p : '';
            const reasoning = typeof p === 'string' ? '' : p.r;
            sent += text;
            thought += reasoning;
            for (const cb of listeners) cb({ id, text, reasoning });
            i += 1;
        }, 150);
        streams.set(id, { stop: () => {
            clearInterval(timer); streams.delete(id);
            resolve({ success: false, stopped: true, error: 'stopped', content: sent, reasoning: thought });
        } });
    });
};
api.nodeChatStop = (id) => {
    record('nodeChatStop', [id]);
    const s = streams.get(id);
    if (s) s.stop();
    return Promise.resolve({ success: !!s });
};

contextBridge.exposeInMainWorld('api', api);
contextBridge.exposeInMainWorld('__chatCalls', () => calls.slice());
