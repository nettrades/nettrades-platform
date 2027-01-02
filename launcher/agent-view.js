// =============================================================================
// FILE: launcher/agent-view.js
// PURPOSE:
//   The assistant that looks into the person's folders (#645, ADR-050) and
//   uses documents (#647), code (#648) and programs with tools (#646), in words
//   and in the form that the chat reads.
//
//   The loop and its rules are in the NODE's daemon, which answers as OpenAI's
//   Responses API does. chunkOf() turns one event of it into a piece of a chat
//   answer, which chat-stream.js reads already; a call that was made comes as
//   a step. stepText() says what was done, endText() why a run ended early.
//
//   index.html loads it as a plain script (AgentView); the main process and
//   the tests load it through module.exports.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    const LABEL = 'nettrades'; // the NODE's own tools (internal/agent)
    const DOCUMENTS = 'documents'; // the person's documents (#647)
    const CODE = 'code'; // code that the model writes (#648)
    const MOST_CODE = 20000; // characters of it that the page shows
    const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
    const word = (v) => (typeof v === 'string' ? v.slice(0, 200) : '');

    /**
     * The request for a chat with tools: { model, messages, ... } as the
     * Responses API has it. use: { files } for the NODE's own, { documents } for
     * the person's documents, { code } for the sandbox, { programs } the names
     * of others. A first message from the system is what the person wants the
     * model to be told (page/presets.js): the NODE puts its own words about the
     * tools behind it.
     */
    function requestOf({ messages: all, ...rest }, { files, documents, code, programs = [] }) {
        const told = all.length > 0 && all[0].role === 'system';
        const messages = told ? all.slice(1) : all;
        return { ...rest, ...(told && { instructions: all[0].content }), input: messages.map(asInput), tools: [...(files ? [LABEL] : []), ...(documents ? [DOCUMENTS] : []), ...(code ? [CODE] : []), ...programs].map((name) => ({ type: 'mcp', server_label: name })) };
    }

    /** A message with pictures, in the words that this API has for them. */
    const asInput = (m) => (!Array.isArray(m.content) ? m : { ...m, content: m.content.map((p) => (p.type === 'image_url' ? { type: 'input_image', image_url: p.image_url.url } : { type: 'input_text', text: p.text })) });

    /** The passages that a search gave the model: where they are, and not what they say. */
    function sourcesOf(item) {
        const all = isObj(item.nettrades) && Array.isArray(item.nettrades.sources) ? item.nettrades.sources : [];
        const whole = (n) => Number.isInteger(n) && n > 0;
        return all.filter((s) => isObj(s) && whole(s.number) && whole(s.passage) && word(s.document))
            .map((s) => ({ number: s.number, document: word(s.document), name: word(s.name), passage: s.passage, heading: word(s.heading), ...(whole(s.page) && { page: s.page }) }));
    }

    /**
     * The sources of an answer: { cited, sources }. The model writes their
     * numbers, like [1] or [1, 2]. When it wrote none, these are all that it got.
     */
    function sourcesIn(content, steps) {
        const all = new Map();
        for (const s of (steps || []).flatMap((step) => step.sources || [])) all.set(s.number, s);
        const numbers = new Set([...String(content).matchAll(/\[(\d+(?:\s*,\s*\d+)*)\]/g)].flatMap((m) => m[1].split(',').map(Number)));
        const list = [...all.values()].sort((a, b) => a.number - b.number);
        const cited = list.filter((s) => numbers.has(s.number));
        return { cited: cited.length > 0, sources: cited.length ? cited : list };
    }

    /** A source on one line. */
    const sourceText = (s) => `[${s.number}] ${[s.name, s.page && `page ${s.page}`, s.heading].filter(Boolean).join(', ')}`;

    /** What a call was: the page gets this, and not what the files said. */
    function stepOf(item) {
        let a = null;
        try { a = JSON.parse(item.arguments); } catch (_) { /* the model wrote something else */ }
        a = isObj(a) ? a : {};
        if (item.server_label === DOCUMENTS) return { tool: word(item.name), path: '', text: word(a.query), ok: item.status === 'completed', sources: sourcesOf(item) };
        if (item.server_label === CODE) return { tool: word(item.name), path: '', text: '', ok: item.status === 'completed', code: typeof a.code === 'string' ? a.code.slice(0, MOST_CODE) : '' };
        if (word(item.server_label) && item.server_label !== LABEL) return { program: word(item.server_label), tool: word(item.name), ok: item.status === 'completed' };
        return { tool: word(item.name), path: word(a.path), text: word(a.text), ok: item.status === 'completed' };
    }

    /** An item that is there: a call, or a program that couldn't be used. */
    function itemOf(item) {
        if (!isObj(item)) return null;
        if (item.type === 'mcp_call') return { step: stepOf(item) };
        return item.type === 'mcp_list_tools' && item.error ? { step: { program: word(item.server_label), tool: '', ok: false, why: word(item.error) } } : null;
    }

    /** An event of a run as a piece of a chat answer, or null when it says nothing. */
    function chunkOf(e) {
        const text = (delta) => ({ choices: [{ delta }] });
        switch (e.type) {
            case 'response.output_text.delta': return text({ content: e.delta });
            case 'response.reasoning_text.delta': return text({ reasoning_content: e.delta });
            case 'response.output_item.added': return isObj(e.item) && e.item.type === 'message' ? { paragraph: true } : null;
            case 'response.output_item.done': return itemOf(e.item);
            case 'response.failed': return { error: (e.response && e.response.error) || 'the assistant stopped with an error' };
            case 'response.completed': return { end: 'stop' };
            case 'response.incomplete': {
                const why = e.response && e.response.incomplete_details && e.response.incomplete_details.reason;
                return { end: why === 'max_output_tokens' ? 'length' : word(why) || 'length' };
            }
            default: return null;
        }
    }

    /** What was done, for the person. organisation: a system that is connected on the Coordinator (connected-tools.js). */
    function stepText({ tool, path, text, ok, program, why, sources = [], organisation, systems = [], change, record, unknown }) {
        if (change && ok) return `✏️ Changed in ${systems.join(', ')}: ${tool}${record ? ` “${record}”` : ''}`;
        if (change) return `✏️ ${tool}: ${unknown ? 'nobody knows whether it was made. ' : ''}${why}`;
        if (organisation && !tool) return `🏢 Your organisation's systems can't be used: ${why}`;
        if (organisation) return ok ? `🏢 Asked ${systems.join(', ')}: ${tool}${why ? ` (${why})` : ''}` : `🏢 ${tool}: ${why}`;
        if (program && !tool) return `🔧 ${program} can't be used: ${why}`;
        if (program) return `🔧 ${ok ? 'Used' : 'Tried'} ${program}: ${tool}${ok ? '' : ', without success'}`;
        const place = path.replace(/^[/\\]+|[/\\]+$/g, '');
        const what = {
            list_files: place && place !== '.' ? `📁 Looked into ${place}` : '📁 Looked at your folders',
            read_file: `📄 Read ${place}`,
            search_documents: `📚 Searched your documents for “${text}”${ok && !sources.length ? ' and found nothing' : ''}`,
            search_files: `🔎 Searched for “${text}”${place && place !== '.' ? ` in ${place}` : ''}`,
        }[tool] || `🔧 ${tool}`;
        if (tool === 'run_python') return ok ? '🧮 Ran code' : '🧮 Ran code, which failed';
        if (tool === 'write_file') return ok ? `✏️ Wrote ${place}` : `✏️ ${place} wasn't changed`;
        return ok ? what : `${what}: not possible`;
    }

    /** Why a run ended before its answer was complete, or ''. */
    const endText = (why) => ({
        max_tool_calls: 'It stopped here: it had looked at as many things as one question may. Ask for one part of it.',
        max_time: 'It stopped here: ten minutes, or half an hour on a slow computer, is the longest that one question may take. Ask for one part of it.',
        max_context: 'It stopped here: what it read is more than this model can hold. Ask about fewer files, or start a new chat.',
    }[why] || '');

    const WHO = (caller) => (caller === 'launcher' ? 'the chat' : 'another program');
    /** What became of a change: the NODE's words for it (change in run.go). */
    const changeText = (d) => (d === 'approved' ? 'changed a file: you allowed it'
        : d.startsWith('refused: the person said no') ? 'wanted to change a file: you didn\'t allow it'
            : 'wanted to change a file: nothing was changed');
    /** A line of the record. */
    function callText(c) {
        if (c.tool === 'write_file') return `${WHO(c.caller)} ${changeText(String(c.decision))}`;
        if (String(c.tool).includes('/')) {
            const [, program, tool] = /^([^/]*)\/(.*)$/s.exec(c.tool);
            const d = String(c.decision);
            const how = { allowed: 'used', approved: 'used, you allowed it:' }[d] || (d.startsWith('refused: the person said no') ? 'wanted to use, you didn\'t allow it:' : 'wanted to use, not done:');
            return `${WHO(c.caller)} ${how} ${program}: ${tool}`;
        }
        const what = { list_files: 'looked into a folder', read_file: 'read a file', search_files: 'searched', search_documents: 'searched your documents', run_python: 'ran code in the sandbox' }[c.tool] || c.tool;
        return `${WHO(c.caller)} ${what}${c.decision === 'allowed' ? '' : ' (not allowed)'}`;
    }

    const api = { LABEL, requestOf, chunkOf, stepText, endText, callText, sourcesIn, sourceText };
    root.AgentView = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
