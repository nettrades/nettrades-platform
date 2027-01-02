// =============================================================================
// FILE: launcher/connected-tools.js
// PURPOSE:
//   The systems that the organisation has connected on its Coordinator, for a
//   model on this computer (#829).
//
//   The NODE lets whoever asks it bring tools of their own (docs/developer/
//   node-agent.md): when the model wants one, the run ends, and goes on with
//   the next request, which has the result. So the Launcher offers these
//   tools and asks the Coordinator itself, as the person who is signed in.
//   The NODE and the model never get the sign-in, or the address of a system.
//
//   The Coordinator has the rules, and looks at them for each question. When
//   it can't be asked, the model is told so and the page shows it; the tools
//   of this computer go on working.
//
//   A tool with "changes" only proposes: connected-changes.js shows the change
//   to the person, and it is made after their yes (#293).
//
//   It has no Electron imports; main/node-chat.js uses it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const coordinatorApi = require('./coordinator-api');
const { requestOf } = require('./agent-view');
const { change } = require('./connected-changes');

const PATH = '/connected-tools';
// As many calls, and as long, as the NODE allows for one question.
const MOST_CALLS = 25;
const MOST_MS = 10 * 60 * 1000;
// A slow computer has more time, once (as `pace` in the NODE's run.go). It is slow
// when the model writes fewer than 10 tokens a second. A token is about 4 letters.
const MORE_MS = 20 * 60 * 1000;
const SLOW = 10;
const LETTERS = 4;
// Longer than the Coordinator waits for a system.
const WAIT_MS = 65_000;
const NAME = /^[a-z][a-z0-9_]{0,63}$/;

/**
 * The tools of the person who is signed in: { success, tools } with
 * { name, title, systems, description, parameters, changes? }, or { success: false, error }.
 * deps: what coordinator-api.js asks with; only a person's session counts.
 */
async function offered(deps) {
    if (!deps.session) return { success: false, error: 'you are not signed in to your organisation' };
    // A Coordinator from before the changes ignores the question about them.
    const r = await coordinatorApi.call(deps, 'GET', `${PATH}?changes=true`);
    if (!r.ok) return { success: false, error: r.status === 404 ? 'the Coordinator is too old for it' : r.error };
    const all = r.data && Array.isArray(r.data.tools) ? r.data.tools : [];
    return { success: true, tools: all.filter((t) => t && NAME.test(t.name) && typeof t.description === 'string' && t.parameters && typeof t.parameters === 'object') };
}

/**
 * One call of a tool: { output, step }, or null after Stop. output is for the
 * model. person: { askPerson, signal } for a change (connected-changes.js).
 */
async function answer(deps, tool, call, person) {
    const step = { organisation: true, tool: String(tool.title || tool.name).slice(0, 200), systems: [], ok: false };
    const no = (why) => ({ output: `Error: ${why} Tell the person that this could not be looked up.`, step: { ...step, why } });
    if (!deps.session) return no('The person is not signed in to their organisation any more.');
    let given;
    try { given = JSON.parse(call.arguments || '{}'); } catch (_) { return no('The arguments are not JSON.'); }
    if (!given || typeof given !== 'object' || Array.isArray(given)) return no('The arguments must be an object.');
    if (tool.changes === true) return change(deps, tool, given, person);
    const r = await coordinatorApi.call({ ...deps, waitMs: WAIT_MS }, 'POST', PATH, { tool: tool.name, arguments: given });
    if (!r.ok) return no(String(r.error).replace(/([^.!?])$/, '$1.'));
    const { text, systems, failed } = r.data || {};
    const names = (list) => (Array.isArray(list) ? list.filter((s) => typeof s === 'string').map((s) => s.slice(0, 100)) : []);
    const [asked, away] = [names(systems), names(failed)];
    return { output: typeof text === 'string' ? text : '', step: { ...step, systems: asked, ok: asked.length > 0, ...(away.length && { why: `no answer from ${away.join(', ')}` }) } };
}

/** What the promise gives, or null as soon as the person presses Stop. */
function unlessStopped(promise, signal) {
    return new Promise((resolve, reject) => {
        const stop = () => resolve(null);
        if (signal.aborted) { stop(); return; }
        signal.addEventListener('abort', stop, { once: true });
        promise.then(resolve, reject).finally(() => signal.removeEventListener('abort', stop));
    });
}

/**
 * A chat in which the model may ask the connected systems.
 *
 *   body   the chat, and use: the tools of this computer (agent-view.js)
 *   deps() who asks the Coordinator, looked up each time: somebody can sign
 *          out in the middle of an answer
 *   send(request, how)  sends one request to the NODE (POST /v1/responses)
 *   how    as for chat-stream.js: { signal, onText, onReasoning, onStep }
 *   askPerson  shows a change to the person; without it none can be proposed
 *
 * Gives one answer of all the runs together, as readChat() does.
 */
async function chat({ body, use, deps, send, how, askPerson, most = MOST_CALLS, mostMs = MOST_MS, moreMs = MORE_MS }) {
    let until = Date.now() + mostMs;
    const request = requestOf(body, use);
    const found = await unlessStopped(offered(deps()), how.signal);
    if (!found) return { success: false, stopped: true, error: 'stopped', content: '', reasoning: '' };
    const tools = new Map((found.tools || []).filter((t) => t.changes !== true || askPerson).map((t) => [t.name, t]));
    if (!tools.size) how.onStep({ organisation: true, tool: '', systems: [], ok: false, why: found.error || 'none is connected for you' });
    request.tools.push(...[...tools.values()].map(({ name, description, parameters }) => ({ type: 'function', name, description, parameters })));

    let [content, reasoning, calls] = ['', '', 0];
    let [worked, called, added] = [0, 0, false]; // the model's time in ms, and the letters of its calls
    // Less than a second is too short to tell.
    const slow = () => worked > 1000 && (content.length + reasoning.length + called) / LETTERS / (worked / 1000) < SLOW;
    for (;;) {
        const items = [];
        // The words of this run begin a new paragraph after those of the last.
        let gap = content ? '\n\n' : '';
        const asked = Date.now();
        const r = await send(request, {
            ...how,
            onText: (t) => { how.onText(gap + t); content += gap + t; gap = ''; },
            onReasoning: (t) => { how.onReasoning(t); reasoning += t; },
            onItem: (item) => items.push(item),
        });
        worked += Date.now() - asked;
        const all = (more) => ({ ...r, ...more, content, reasoning });
        const wanted = items.filter((i) => i.type === 'function_call');
        if (!r.success || r.finishReason !== 'stop' || !wanted.length) return all();
        request.input = [...request.input, ...items];
        called += wanted.reduce((sum, c) => sum + String(c.arguments || '').length, 0);
        for (const call of wanted) {
            if (calls >= most) return all({ finishReason: 'max_tool_calls' });
            if (Date.now() > until && !added && slow()) [until, added] = [until + moreMs, true];
            if (Date.now() > until) return all({ finishReason: 'max_time' });
            calls += 1;
            const tool = tools.get(call.name);
            const began = Date.now();
            const person = { signal: how.signal, askPerson };
            let got = { output: 'Error: there is no such tool.' };
            // A change that is allowed is waited for, also after Stop.
            if (tool && tool.changes === true) got = await answer(deps(), tool, call, person);
            else if (tool) got = await unlessStopped(answer(deps(), tool, call, person), how.signal);
            // The time in which the person reads is not the model's.
            if (tool && tool.changes === true) until += Date.now() - began;
            if (!got) return all({ success: false, stopped: true, error: 'stopped' });
            if (got.step) how.onStep(got.step);
            if (how.signal.aborted) return all({ success: false, stopped: true, error: 'stopped' });
            request.input.push({ type: 'function_call_output', call_id: call.call_id, output: got.output });
        }
    }
}

module.exports = { offered, chat };
