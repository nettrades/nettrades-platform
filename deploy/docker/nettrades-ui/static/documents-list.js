// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/documents-list.js
// PURPOSE:
//   A list of documents that the chat can answer from: add some, see how far
//   each one is, open and delete them. The page /documents has it for a
//   workspace (documents.js), and a project for its own (projects.js).
//
//     const list = DocumentsList({ workspace, project, about, none })
//     page.append(list.element); await list.show();
//
//       workspace()   the ID of the workspace it is about
//       project       the ID of a project, for its documents; without it those
//                     of the workspace
//       about, none   the sentence above the list, and the one when it is empty
//
//     DocumentsList.call(method, path, more)   one request about documents
//
//   While a document is being prepared, the list looks again by itself, as long
//   as it is on the page. Texts are set as text (dom.js), never read as HTML.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const MOST_AT_ONCE = 2; // uploads
    const LOOK_MS = 4000; // while a document is being prepared
    const LOOK_FOR_MS = 10 * 60 * 1000; // then the person can open it again
    const KINDS = '.pdf,.docx,.xlsx,.pptx,.odt,.ods,.odp,.txt,.md,.csv';

    /** One request to the Coordinator, which the app passes on (app/documents.py). Throws an Error for a person. */
    async function call(method, path, { workspace, ...more } = {}) {
        let r;
        try {
            r = await fetch(`/ui/documents/${path}`, { method, ...more, headers: { ...(workspace && { 'X-NETTRADES-Workspace': workspace }), ...more.headers } });
        } catch { throw new Error('the connection was lost'); }
        if (r.status === 401) location.href = `/auth/login?next=${location.pathname}`;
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

    function DocumentsList({ workspace, project, about, none: nothing }) {
        let next = null; // where the list goes on
        let until = Date.now() + LOOK_FOR_MS; // how long to look by itself
        let looking = 0;

        const ask = (method, path, more) => call(method, path, { workspace: workspace(), ...more });
        const inProject = project ? `&project=${encodeURIComponent(project)}` : '';
        const told = h('ul', { class: 'documents-told', role: 'status' });
        const rows = h('tbody', {});
        const more = h('button', { type: 'button', class: 'btn btn-secondary', hidden: '', click: () => show(next) }, 'Show more');
        const none = h('p', { class: 'hint', hidden: '' }, nothing);
        const tell = (text) => told.append(h('li', {}, text));

        function row(d) {
            const at = `/ui/documents/content/${encodeURIComponent(d.file_id)}${workspace() ? `?workspace=${encodeURIComponent(workspace())}` : ''}`;
            const line = h('tr', {},
                h('td', {}, h('a', { href: at, download: '', class: 'link' }, d.name), h('small', {}, size(d.size))),
                h('td', {}, stateOf(d)),
                h('td', {}, new Date(d.created_at).toLocaleDateString(), h('small', {}, d.created_by_name)),
                h('td', {}, h('button', { type: 'button', class: 'btn btn-secondary btn-small', 'aria-label': `Delete ${d.name}`, click: async () => {
                    if (!confirm(`Delete "${d.name}"? Nobody can open it or get answers from it any more.`)) return;
                    try { await ask('DELETE', `files/${d.file_id}`); line.remove(); none.hidden = rows.children.length > 0; } catch (e) { tell(`${d.name} was not deleted: ${e.message}.`); }
                } }, 'Delete')));
            return line;
        }

        /** The first documents, or those after the ones that are shown. */
        async function show(before) {
            clearTimeout(looking);
            const from = workspace();
            try {
                const found = await ask('GET', `documents?limit=50${inProject}${before ? `&before=${before}` : ''}`);
                if (from !== workspace()) return; // another one was chosen meanwhile
                const lines = found.documents.map(row);
                if (before) rows.append(...lines); else rows.replaceChildren(...lines);
                next = found.next;
                more.hidden = !next;
                none.hidden = rows.children.length > 0;
                const waiting = found.documents.some((d) => d.state === 'waiting');
                // Not while the person reads further down.
                if (!before && waiting && Date.now() < until) looking = setTimeout(() => (document.hidden || !element.isConnected ? null : show()), LOOK_MS);
            } catch (e) { tell(`The documents can't be shown: ${e.message}.`); }
        }

        async function add(files) {
            told.replaceChildren();
            const waiting = [...files];
            const one = async () => {
                for (let file = waiting.shift(); file; file = waiting.shift()) {
                    const line = h('li', {}, `${file.name}: is being uploaded…`);
                    told.append(line);
                    try {
                        await ask('PUT', `upload?name=${encodeURIComponent(file.name)}${inProject}`, { body: file, headers: { 'Content-Type': 'application/octet-stream' } });
                        line.remove();
                        until = Date.now() + LOOK_FOR_MS;
                        await show();
                    } catch (e) { line.textContent = `${file.name} was not added: ${e.message}.`; }
                }
            };
            await Promise.all(Array.from({ length: MOST_AT_ONCE }, one));
        }

        const input = h('input', { type: 'file', multiple: '', accept: KINDS, 'aria-label': 'Documents to add', change: () => { add(input.files).finally(() => { input.value = ''; }); } });
        const drop = h('div', { class: 'documents-drop',
            dragover: (e) => { e.preventDefault(); drop.classList.add('over'); },
            dragleave: () => drop.classList.remove('over'),
            drop: (e) => { e.preventDefault(); drop.classList.remove('over'); add(e.dataTransfer.files); } },
        h('button', { type: 'button', class: 'btn btn-primary', click: () => input.click() }, 'Add documents'), input,
        h('p', { class: 'hint' }, 'Or drop them here: PDF, Word, Excel, PowerPoint, OpenDocument and text files.'));
        const element = h('div', {},
            h('p', { class: 'hint' }, about),
            drop, told,
            h('div', { class: 'documents-list' }, h('table', { class: 'data-table' },
                h('thead', {}, h('tr', {}, ['Name', 'State', 'Added', ''].map((t) => h('th', {}, t)))), rows)),
            none, more);

        // The page was in the background, where it doesn't look.
        const back = () => {
            if (!element.isConnected) document.removeEventListener('visibilitychange', back);
            else if (!document.hidden && Date.now() < until) show();
        };
        document.addEventListener('visibilitychange', back);
        return { element, show: () => show(), clear: () => told.replaceChildren() };
    }

    root.DocumentsList = Object.assign(DocumentsList, { call });
}(window));
