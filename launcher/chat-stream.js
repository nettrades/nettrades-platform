// =============================================================================
// FILE: launcher/chat-stream.js
// PURPOSE:
//   Asks for a chat answer and reads it as it is written: from the model on
//   this computer (node-daemon.js) and from the Coordinator
//   (main/coordinator-chat.js). Both serve POST /v1/chat/completions, as
//   OpenAI does. A chat that may look into folders (#645) is asked at
//   POST /v1/responses, and agent-view.js reads its events. It has no Electron imports; the tests use a real server.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { chunkOf } = require('./agent-view');

// A streamed answer (#347) that sends nothing for this long has stalled.
const STREAM_IDLE_MS = 60000;
// The most text one streamed answer may hold: far above any real answer,
// low enough that a runaway stream cannot exhaust the Launcher's memory.
const STREAM_MAX_BYTES = 8 * 1024 * 1024;
const MAX_LINE = 1048576;

/** The reason in a refusal: OpenAI's { error: { message } }, or { detail }. */
function reasonOf(text, status) {
    let j = null;
    try { j = JSON.parse(text); } catch (_) { /* not JSON: the status has to do */ }
    const said = j && (j.error ? (typeof j.error === 'string' ? j.error : j.error.message) : j.detail);
    return typeof said === 'string' && said ? said : `HTTP ${status}`;
}

/**
 * Sends the question with stream:true and reads the Server-Sent Events of the
 * answer. Each is `data: <JSON>`, an OpenAI chat.completion.chunk whose
 * choices[0].delta.content is the next piece of text, and the last is
 * `data: [DONE]`.
 *
 *   to             { host, port, path } of the server
 *   impl           http, or https
 *   headers        what goes with the question: who asks. It never appears in
 *                  the result
 *   body           the question
 *   who            who answers, for the messages: "the model on this computer"
 *   onText(piece)  called for each piece of text, in order
 *   onReasoning(piece)  called for each piece of a reasoning model's
 *                  thinking, which comes apart from the answer
 *   onStep(step)   called for each thing that the assistant looked at
 *   onItem(item)   called for each finished item of a run with tools, as the
 *                  Responses API has it (connected-tools.js)
 *   signal         an AbortSignal: aborting ends the request (Stop), so the
 *                  model stops writing
 *   firstMs        the wait for the beginning; allows for a model that has to
 *                  be loaded
 *   idleMs         the longest silence once the stream has started
 *   maxBytes       the most text kept, thinking and answer together; more
 *                  fails the answer
 *   needsEnd       whether an answer without an end is one that broke off
 *
 * Resolves (never rejects) with { success, content, reasoning, finishReason }
 * or { success: false, error, status?, stopped?, content, reasoning }.
 * content and reasoning are always the text received so far, so a stopped or
 * failed answer can still be shown. by, if the server says it, is who answers:
 * { model, where }; conversation is where the Coordinator keeps the question
 * and the answer (organisation-chats.js), also when it refuses. Lines that are not `data:` (comments, other events) and
 * data that is not JSON are skipped.
 */
function readChat({ to, impl, headers = {}, body, who, onText = () => {}, onReasoning = () => {}, onStep = () => {}, onItem = () => {}, signal, firstMs, idleMs = STREAM_IDLE_MS, maxBytes = STREAM_MAX_BYTES, needsEnd = false }) {
    return new Promise((resolve) => {
        const payload = JSON.stringify({ ...body, stream: true });
        let content = '';
        let reasoning = '';
        let kept = 0; // bytes of content + reasoning
        let finishReason = null;
        let speed; // how fast the answer was written, from the last piece
        let named = null; // the model, as the engine calls it
        let by = null;
        let conversation = null;
        let settled = false;
        let timer = null;
        let req = null;
        const finish = (r) => {
            if (settled) return;
            settled = true;
            clearTimeout(timer);
            if (signal) signal.removeEventListener('abort', onAbort);
            if (req) req.destroy();
            resolve({ ...r, ...(by && { by: { ...by, model: by.model || named || '' } }), ...(conversation && { conversation }), content, reasoning });
        };
        const arm = (ms, why) => {
            clearTimeout(timer);
            timer = setTimeout(() => finish({ success: false, error: why }), ms);
        };
        const onAbort = () => finish({ success: false, stopped: true, error: 'stopped' });
        if (signal) {
            if (signal.aborted) { onAbort(); return; }
            signal.addEventListener('abort', onAbort);
        }

        // One SSE event's data line. Returns false when the stream is over.
        const onData = (data) => {
            if (data === '[DONE]') { finish({ success: true, finishReason, speed }); return false; }
            let j;
            try { j = JSON.parse(data); } catch (_) { return true; }
            if (j && typeof j.type === 'string' && j.type.startsWith('response.')) {
                if (j.type === 'response.output_item.done' && j.item && typeof j.item === 'object') onItem(j.item);
                j = chunkOf(j) || {};
                if (j.end) { finish({ success: true, finishReason: j.end, speed }); return false; }
                if (j.step) { try { onStep(j.step); } catch (_) { /* ignore */ } return true; }
                // The model wrote something, looked, and writes again.
                if (j.paragraph) j = content ? { choices: [{ delta: { content: '\n\n' } }] } : {};
            }
            if (j && j.error) {
                const m = typeof j.error === 'string' ? j.error : j.error.message;
                finish({ success: false, error: typeof m === 'string' && m ? m : 'the model stopped with an error' });
                return false;
            }
            if (j && typeof j.model === 'string') named = j.model;
            if (j && j.nettrades && j.nettrades.conversation) conversation = j.nettrades.conversation;
            const about = j && j.nettrades && j.nettrades.answered_by;
            if (about) by = { model: typeof about.model === 'string' ? about.model : '', where: String(about.where) };
            const t = j && j.timings;
            if (t && t.predicted_n > 1 && Number.isFinite(t.predicted_per_second)) speed = { tokens: t.predicted_n, perSecond: t.predicted_per_second };
            const choice = j && Array.isArray(j.choices) ? j.choices[0] : null;
            if (!choice) return true;
            if (choice.finish_reason) finishReason = choice.finish_reason;
            const d = choice.delta || {};
            const thought = typeof d.reasoning_content === 'string' ? d.reasoning_content : d.reasoning;
            const think = typeof thought === 'string' ? thought : '';
            const piece = typeof d.content === 'string' ? d.content : '';
            if (!think && !piece) return true;
            const more = Buffer.byteLength(think) + Buffer.byteLength(piece);
            if (kept + more > maxBytes) {
                finish({ success: false, error: `the answer is too long: stopped at ${Math.round(maxBytes / 1048576)} MiB` });
                return false;
            }
            kept += more;
            // A page that went away must not break the stream.
            if (think) { reasoning += think; try { onReasoning(think); } catch (_) { /* ignore */ } }
            if (piece) { content += piece; try { onText(piece); } catch (_) { /* ignore */ } }
            return true;
        };

        arm(firstMs, `${who} did not start answering within ${Math.round(firstMs / 1000)} s`);
        req = impl.request({
            ...to, method: 'POST', agent: false,
            headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(payload), Accept: 'text/event-stream', ...headers },
        }, (res) => {
            res.setEncoding('utf8');
            if (res.statusCode !== 200) {
                // A refusal or an error is a JSON body, not a stream.
                let text = '';
                res.on('data', (c) => { if (text.length < 65536) text += c; });
                res.on('end', () => {
                    try { conversation = JSON.parse(text).nettrades.conversation || null; } catch (_) { /* it isn't kept anywhere */ }
                    finish({ success: false, status: res.statusCode, error: reasonOf(text, res.statusCode) });
                });
                return;
            }
            // Until the first data arrives the first-answer timer keeps
            // running: a long prompt can take a while before the first
            // token. After that, a silence longer than idleMs is a stall.
            const idleWhy = `${who} stopped sending for ${Math.round(idleMs / 1000)} s`;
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
                if (buf.length > MAX_LINE) finish({ success: false, error: `${who} sent a line over 1 MiB` });
            });
            res.on('end', () => {
                if (!settled && buf.startsWith('data:')) onData(buf.slice(5).trim());
                if (needsEnd && !finishReason) finish({ success: false, error: 'the connection was lost' });
                // No [DONE]: the text that arrived is the answer.
                finish({ success: true, finishReason, speed });
            });
            res.on('error', (e) => finish({ success: false, error: e.message }));
        });
        req.on('error', (e) => finish({ success: false, error: e.message }));
        req.end(payload);
    });
}

module.exports = { readChat, STREAM_IDLE_MS, STREAM_MAX_BYTES };
