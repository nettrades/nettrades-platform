// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/documents.js
// PURPOSE:
//   The page /documents (templates/documents.html): the documents that the
//   chat can answer from. Every member of the workspace sees them, adds some
//   and can open them; who added one, or manages the workspace, deletes it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */
'use strict';

const MOST_AT_ONCE = 2; // uploads
const LOOK_MS = 4000; // while a document is being prepared
const LOOK_FOR_MS = 10 * 60 * 1000; // then the person can reload the page
const KINDS = '.pdf,.docx,.xlsx,.pptx,.odt,.ods,.odp,.txt,.md,.csv';

let workspace = '';
let next = null; // where the list goes on
let until = 0; // how long to look by itself
let looking = 0;

/** One request to the Coordinator, which the app passes on (app/documents.py). Throws an Error for a person. */
async function call(method, path, more = {}) {
    let r;
    try {
        r = await fetch(`/ui/documents/${path}`, { method, ...more, headers: { ...(workspace && { 'X-NETTRADES-Workspace': workspace }), ...more.headers } });
    } catch { throw new Error('the connection was lost'); }
    if (r.status === 401) location.href = '/auth/login?next=/documents';
    const data = await r.json().catch(() => ({}));
    if (r.ok) return data;
    const said = data.detail || data.error?.message;
    throw new Error(typeof said === 'string' ? said : r.status === 413 ? 'it is too large' : `HTTP ${r.status}`);
}

const size = (bytes) => (bytes < 1024 ** 2 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 ** 2).toFixed(1)} MB`);

/** How far a document is, in words. */
function stateOf(d) {
    if (d.state === 'waiting') return 'Is being read…';
    if (d.state === 'failed') return h('span', { class: 'documents-bad' }, `Can't be used: ${d.reason}`);
    const missing = d.without_text ? `${d.without_text} ${d.without_text === 1 ? 'page has' : 'pages have'} no text, such as a scan` : '';
    return ['Ready', h('small', {}, [missing, d.cut && 'it is too long: the end is missing'].filter(Boolean).join('; '))];
}

const told = h('ul', { class: 'documents-told', role: 'status' });
const rows = h('tbody', {});
const more = h('button', { class: 'btn btn-secondary', hidden: '', click: () => show(next) }, 'Show more');
const none = h('p', { class: 'hint', hidden: '' }, 'There are no documents in this workspace yet.');
const tell = (text) => told.append(h('li', {}, text));

function row(d) {
    const at = `/ui/documents/content/${encodeURIComponent(d.file_id)}${workspace ? `?workspace=${encodeURIComponent(workspace)}` : ''}`;
    const line = h('tr', {},
        h('td', {}, h('a', { href: at, download: '', class: 'link' }, d.name), h('small', {}, size(d.size))),
        h('td', {}, stateOf(d)),
        h('td', {}, new Date(d.created_at).toLocaleDateString(), h('small', {}, d.created_by_name)),
        h('td', {}, h('button', { class: 'btn btn-secondary btn-small', 'aria-label': `Delete ${d.name}`, click: async () => {
            if (!confirm(`Delete "${d.name}"? Nobody can open it or get answers from it any more.`)) return;
            try { await call('DELETE', `files/${d.file_id}`); line.remove(); none.hidden = rows.children.length > 0; } catch (e) { tell(`${d.name} was not deleted: ${e.message}.`); }
        } }, 'Delete')));
    return line;
}

/** The first documents, or those after the ones that are shown. */
async function show(before) {
    clearTimeout(looking);
    try {
        const found = await call('GET', `documents?limit=50${before ? `&before=${before}` : ''}`);
        const lines = found.documents.map(row);
        if (before) rows.append(...lines); else rows.replaceChildren(...lines);
        next = found.next;
        more.hidden = !next;
        none.hidden = rows.children.length > 0;
        const waiting = found.documents.some((d) => d.state === 'waiting');
        // Not while the person reads further down.
        if (!before && waiting && Date.now() < until) looking = setTimeout(() => (document.hidden ? null : show()), LOOK_MS);
    } catch (e) { tell(`The documents can't be shown: ${e.message}.`); }
}
document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() < until) show(); });

async function add(files) {
    told.replaceChildren();
    const waiting = [...files];
    const one = async () => {
        for (let file = waiting.shift(); file; file = waiting.shift()) {
            const line = h('li', {}, `${file.name}: is being uploaded…`);
            told.append(line);
            try {
                await call('PUT', `upload?name=${encodeURIComponent(file.name)}`, { body: file, headers: { 'Content-Type': 'application/octet-stream' } });
                line.remove();
                until = Date.now() + LOOK_FOR_MS;
                await show();
            } catch (e) { line.textContent = `${file.name} was not added: ${e.message}.`; }
        }
    };
    await Promise.all(Array.from({ length: MOST_AT_ONCE }, one));
}

async function start() {
    const me = await call('GET', 'identity/me');
    const all = Object.entries(me.workspace_names || {});
    const choice = h('select', { 'aria-label': 'Workspace', change: () => {
        workspace = choice.value;
        localStorage.setItem('nettrades-workspace', workspace);
        told.replaceChildren();
        show();
    } }, all.map(([id, name]) => h('option', { value: id }, name)));
    choice.value = localStorage.getItem('nettrades-workspace') || me.default_workspace_id;
    if (choice.selectedIndex < 0) choice.selectedIndex = 0;
    workspace = choice.value;
    const input = h('input', { type: 'file', multiple: '', accept: KINDS, change: () => { add(input.files).finally(() => { input.value = ''; }); } });
    const drop = h('div', { class: 'documents-drop',
        dragover: (e) => { e.preventDefault(); drop.classList.add('over'); },
        dragleave: () => drop.classList.remove('over'),
        drop: (e) => { e.preventDefault(); drop.classList.remove('over'); add(e.dataTransfer.files); } },
    h('button', { class: 'btn btn-primary', click: () => input.click() }, 'Add documents'), input,
    h('p', { class: 'hint' }, 'Or drop them here: PDF, Word, Excel, PowerPoint, OpenDocument and text files.'));
    document.getElementById('page').append(h('div', { class: 'card' },
        h('div', { class: 'card-head' }, h('h3', {}, 'Documents of this workspace'), all.length > 1 && choice),
        h('p', { class: 'hint' }, 'In the chat, turn on "📚 Documents" to get answers from them, with the passages they come from. Every member of the workspace can open them. They stay on your organisation\'s computers.'),
        drop, told,
        h('div', { class: 'documents-list' }, h('table', { class: 'data-table' },
            h('thead', {}, h('tr', {}, ['Name', 'State', 'Added', ''].map((t) => h('th', {}, t)))), rows)),
        none, more));
    until = Date.now() + LOOK_FOR_MS;
    await show();
}

start().catch((e) => { document.getElementById('page').append(h('p', { class: 'hint', role: 'status' }, `The documents can't be shown: ${e.message}.`)); });
