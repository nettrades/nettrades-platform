// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/api-docs.js
// PURPOSE:
//   The page /developer (templates/api-docs.html, #637): every address of the
//   Coordinator's API, by subject, with what it takes and answers, and an
//   example to copy. It reads the Coordinator's own description in the OpenAPI
//   format (src/core/routes/api_description.py), so it always fits the version
//   that runs. It sends nothing itself.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */
'use strict';

const page = document.getElementById('api');
const METHODS = ['get', 'post', 'put', 'patch', 'delete'];
const DEEPEST = 4; // how many levels of a body are shown

/** What a "$ref" stands for. */
function meant(schema, all) {
    const name = schema?.$ref?.split('/').at(-1);
    return name ? { title: name, ...all[name] } : schema || {};
}

/** The kind of a value in a few words: "text", "list of numbers". */
function kind(schema, all) {
    const s = meant(schema, all);
    if (s.enum) return `one of ${s.enum.map((v) => JSON.stringify(v)).join(', ')}`;
    if (s.const !== undefined) return JSON.stringify(s.const);
    const choice = s.anyOf || s.oneOf || s.allOf;
    if (choice) return [...new Set(choice.map((c) => kind(c, all)))].join(' or ');
    if (s.type === 'array') return `list of ${kind(s.items, all)}`;
    return { string: s.format || 'text', integer: 'whole number', number: 'number', boolean: 'true or false', object: s.title || 'object', null: 'null' }[s.type] || 'anything';
}

function limits(s) {
    const said = [
        s.minimum !== undefined && `at least ${s.minimum}`, s.maximum !== undefined && `at most ${s.maximum}`,
        s.minLength > 0 && `at least ${s.minLength} characters`, s.maxLength !== undefined && `at most ${s.maxLength} characters`,
        s.default !== undefined && s.default !== null && `${JSON.stringify(s.default)} when it is left out`,
    ].filter(Boolean);
    return said.length ? `, ${said.join(', ')}` : '';
}

/** The objects inside a value: its own, one of its choices, or of its list. */
function objectIn(schema, all) {
    const s = meant(schema, all);
    if (s.properties) return s;
    return [s.items, ...(s.anyOf || s.oneOf || s.allOf || [])].filter(Boolean).map((x) => meant(x, all)).find((x) => x.properties) || null;
}

function field(name, schema, needed, all, level) {
    const s = meant(schema, all);
    const inside = level < DEEPEST && objectIn(schema, all);
    return h('li', {}, h('code', {}, name), ' ', h('small', {}, `${kind(schema, all)}${limits(s)}${needed ? ', needed' : ''}`),
        s.description && ` ${s.description}`, inside && fields(inside, all, level + 1));
}

const fields = (object, all, level = 0) => h('ul', { class: 'api-fields' },
    Object.entries(object.properties).map(([name, s]) => field(name, s, object.required?.includes(name), all, level)));

const jsonOf = (content) => content?.['application/json']?.schema;

/** Something to start from: the fields that are needed. */
function example(schema, all, level = 0) {
    const s = meant(schema, all);
    if (s.default !== undefined && s.default !== null) return s.default;
    if (s.enum) return s.enum[0];
    if (s.const !== undefined) return s.const;
    const choice = s.anyOf || s.oneOf || s.allOf;
    if (choice) return example(choice[0], all, level);
    if (s.type === 'array') return level < DEEPEST ? [example(s.items, all, level + 1)] : [];
    if (s.properties && level < DEEPEST) return Object.fromEntries((s.required || []).map((n) => [n, example(s.properties[n], all, level + 1)]));
    return { string: 'text', integer: s.minimum ?? 1, number: s.minimum ?? 1, boolean: true }[s.type] ?? {};
}

/** For a terminal. The key stays out of the command line's history. */
function command(method, path, body, all) {
    const sends = body ? ` \\\n  -H 'Content-Type: application/json' \\\n  -d '${JSON.stringify(example(body, all)).replaceAll("'", "'\\''")}'` : '';
    return `curl -X ${method.toUpperCase()} '${location.origin}/api${path}' \\\n  -H "Authorization: Bearer $NETTRADES_API_KEY"${sends}`;
}

function details(method, path, call, all) {
    const body = jsonOf(call.requestBody?.content);
    const object = body && objectIn(body, all);
    return h('div', {},
        call.description && call.description !== call.summary && h('p', { class: 'api-text' }, call.description),
        call.parameters?.length && [h('h4', {}, 'In the address and the headers'), h('ul', { class: 'api-fields' }, call.parameters.map((p) => field(p.name, { description: p.description, ...meant(p.schema, all) }, p.required, all, 0)))],
        body && [h('h4', {}, 'What is sent'), object ? fields(object, all) : h('p', {}, kind(body, all))],
        h('h4', {}, 'What comes back'),
        h('ul', { class: 'api-fields' }, Object.entries(call.responses || {}).map(([status, r]) => {
            const answer = objectIn(jsonOf(r.content), all);
            return h('li', {}, h('code', {}, status), ` ${r.description}`, answer && status < '400' && fields(answer, all));
        })),
        h('h4', {}, 'Example'),
        h('pre', { class: 'api-example', tabindex: '0' }, command(method, path, body, all)));
}

function show(api) {
    const all = api.components?.schemas || {};
    const groups = new Map();
    for (const [path, calls] of Object.entries(api.paths)) {
        for (const method of METHODS.filter((m) => calls[m])) {
            const call = calls[method];
            const subject = call.tags?.[0] || 'the service';
            // The details are made when somebody opens them.
            const row = h('details', { class: 'api-call' }, h('summary', {}, h('span', { class: 'api-method' }, method.toUpperCase()), h('code', {}, path), ' ', call.summary));
            row.addEventListener('toggle', () => row.append(details(method, path, call, all)), { once: true });
            row.words = `${method} ${path} ${call.summary} ${call.description || ''} ${subject}`.toLowerCase();
            groups.set(subject, [...(groups.get(subject) || []), row]);
        }
    }
    const parts = [...groups].sort(([a], [b]) => a.localeCompare(b)).map(([subject, rows]) => {
        const count = h('span', {}, ` (${rows.length})`);
        return { rows, count, el: h('details', { class: 'card api-group' }, h('summary', {}, subject[0].toUpperCase() + subject.slice(1), count), rows) };
    });
    const found = h('p', { class: 'hint', role: 'status' });
    const search = h('input', { class: 'api-search', type: 'search', 'aria-label': 'Search the API', placeholder: 'Search: documents, /v1/models …', input: find });
    function find() {
        const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
        let sum = 0;
        for (const { rows, count, el } of parts) {
            for (const row of rows) row.hidden = !words.every((w) => row.words.includes(w));
            const here = rows.filter((row) => !row.hidden).length;
            count.textContent = ` (${here})`;
            el.hidden = !here;
            el.open = words.length > 0;
            sum += here;
        }
        found.textContent = sum ? `${sum} addresses` : 'Nothing has all of these words.';
    }
    page.replaceChildren(
        h('p', { class: 'hint' }, 'A program uses an API key. What it may do is up to the key; what administrators do needs somebody who is signed in, or a service account. ', h('a', { class: 'link', href: '/keys' }, 'My API keys')),
        search, found, ...parts.map((p) => p.el));
    find();
}

async function load() {
    page.replaceChildren(h('p', { role: 'status' }, 'Loading …'));
    let r = null;
    try {
        r = await fetch('/ui/api-description');
    } catch {
        // Said below.
    }
    if (r?.status === 401) { location.href = '/auth/login?next=/developer'; return; }
    const answer = await r?.json().catch(() => null);
    if (r?.ok && answer?.paths) { show(answer); return; }
    const said = r ? `This can't be shown: ${answer?.detail || answer?.error?.message || `HTTP ${r.status}`}.` : "This page can't be reached. Is this computer still connected?";
    page.replaceChildren(h('section', { class: 'card' }, h('p', { role: 'alert' }, said), h('button', { type: 'button', class: 'btn btn-secondary', click: load }, 'Try again')));
}

load();
