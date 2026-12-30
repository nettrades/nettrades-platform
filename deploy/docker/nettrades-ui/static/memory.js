// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/memory.js
// PURPOSE:
//   What the assistant remembers about the person, in the chat (#282). The
//   Coordinator keeps it (src/core/memories.py), for one person in one
//   workspace.
//
//     Memory.load(workspace)        reads it, and shows the way there when the
//                                   organisation allows it or something is left
//     Memory.isOn()                 whether a question asks for it
//     Memory.open({ text, conversation })   the dialog: everything that is
//                                   remembered, to change, delete, download or
//                                   bring from another assistant
//     Memory.used(ids, workspace)   under an answer: what the model was given
//
//   An answer knows only the IDs, so what was deleted since is not shown there
//   either. Texts are set as text (dom.js), never read as HTML.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, Conversations */

(function (root) {
    'use strict';

    const LONGEST = 500; // characters, as the Coordinator has it
    const entry = document.getElementById('memory-open');
    let now = null; // the Coordinator's last answer: allowed, wanted, on, memories
    let here; // the workspace that it is about
    let asked = 0;

    const call = (method, path, body, workspace = here) => Conversations.call(method, path, body, workspace, 'memories');
    const count = (n, one, more) => (n === 1 ? `1 ${one}` : `${n} ${more}`);
    const button = (text, click, look = '') => h('button', { type: 'button', class: look, click }, text);

    async function load(workspace) {
        here = workspace;
        const mine = ++asked;
        let found = null;
        try { found = await call('GET', ''); } catch { /* the chat works without it */ }
        if (mine !== asked) return; // another workspace was chosen meanwhile
        now = found;
        entry.hidden = !now || !(now.allowed || now.memories.length);
    }

    const isOn = () => Boolean(now?.on);

    // -------------------------------------------------------------------------
    // The dialog
    // -------------------------------------------------------------------------
    function download(all) {
        const url = URL.createObjectURL(new Blob([JSON.stringify(all, null, 2)], { type: 'application/json' }));
        h('a', { href: url, download: 'memory.json' }).click();
        URL.revokeObjectURL(url);
    }

    /** What became of a file of another assistant, for a person. */
    function uploaded(r) {
        return [
            `${count(r.added, 'was added', 'were added')}.`,
            r.known > 0 && `${count(r.known, 'was', 'were')} there already.`,
            r.full > 0 && `${count(r.full, 'found', 'found')} no room: there can be ${r.most}.`,
            r.too_long > 0 && `${count(r.too_long, 'is', 'are')} longer than ${r.longest} characters. Add them in shorter words: ${r.too_long_begin.map((t) => `“${t}…”`).join(', ')}`,
        ].filter(Boolean).join(' ');
    }

    function open({ text = '', conversation } = {}) {
        // A browser may say late that the last one was closed.
        document.querySelector('.memory-dialog')?.remove();
        const list = h('ul', { class: 'memory-list' });
        const status = h('p', { role: 'status', class: 'memory-status' });
        const say = (what, bad = false) => { status.textContent = what; status.classList.toggle('failed', bad); };

        /** Does something, reads everything again and says what became of it. */
        async function act(what, done) {
            try {
                const said = await what();
                await load(here);
                show();
                say(typeof done === 'function' ? done(said) : done);
                return true;
            } catch (e) {
                say(`Not done: ${e.message}.`, true);
                return false;
            }
        }

        // ─── The switch ───
        const tick = h('input', { type: 'checkbox', change: () => act(() => call('PUT', '/choice', { wanted: tick.checked }), tick.checked ? 'It is used in your answers from now on.' : 'It is not used any more. What is there stays until you delete it.').then((ok) => { if (!ok) tick.checked = !tick.checked; }) });
        const line = h('label', { class: 'memory-switch' }, tick, 'Remember things about me, and use them in answers');
        const refused = h('p', {}, 'Your organisation doesn’t allow a memory in this workspace any more. Nothing here is used. You can still download or delete it.');

        // ─── One of them ───
        function item(m) {
            const el = h('li', {});
            const view = () => el.replaceChildren(h('span', {}, m.text),
                now.on && button('Change', edit),
                button('Delete', () => act(() => call('DELETE', `/${m.memory_id}`), 'Deleted.')));
            function edit() {
                const input = h('input', { type: 'text', maxlength: LONGEST, required: true, value: m.text, 'aria-label': 'What to remember' });
                el.replaceChildren(h('form', { submit: (e) => { e.preventDefault(); act(() => call('PUT', `/${m.memory_id}`, { text: input.value }), 'Saved.'); } },
                    input, h('button', { type: 'submit' }, 'Save'), button('Cancel', view)));
                input.focus();
            }
            view();
            return el;
        }

        // ─── A new one ───
        const input = h('input', { type: 'text', maxlength: LONGEST, required: true, value: text.replace(/\s+/g, ' ').trim().slice(0, LONGEST), placeholder: 'For example: I work in metres', 'aria-label': 'Something to remember' });
        const adding = h('form', { submit: async (e) => {
            e.preventDefault();
            const body = { text: input.value, ...(conversation && { conversation_id: conversation }) };
            if (await act(() => call('POST', '', body), (r) => (r.memory_id ? 'Remembered.' : 'This is remembered already.'))) input.value = '';
        } }, input, h('button', { type: 'submit', class: 'main' }, 'Remember'));

        // ─── From another assistant ───
        const content = h('textarea', { rows: 4, 'aria-label': 'What the other assistant gave out' });
        const file = h('input', { type: 'file', accept: '.json,.txt,.md', 'aria-label': 'A file of the other assistant', change: async () => { if (file.files[0]) content.value = await file.files[0].text(); } });
        const other = h('details', {}, h('summary', {}, 'Bring it from another assistant'),
            h('p', {}, 'Ask the other assistant to write down everything it remembers about you, one thing on each line, or download it there. Paste it here, or choose the file. It is only read: nothing in it is done.'),
            content, file,
            button('Add all', () => act(() => call('POST', '/upload', { content: content.value }), (r) => { content.value = ''; file.value = ''; return uploaded(r); })));

        const forget = button('Forget everything…', async () => {
            if (await Conversations.sure(`Delete ${count(now.memories.length, 'memory', 'memories')} in this workspace? They can’t be brought back.`, 'Forget everything')) act(() => call('DELETE', '?all=true'), 'Everything is forgotten.');
        }, 'danger');
        const take = button('Download', () => act(async () => download(await call('GET', '/download')), 'Downloaded.'));

        function show() {
            entry.hidden = false;
            tick.checked = now.wanted;
            line.hidden = !now.allowed;
            refused.hidden = now.allowed;
            for (const part of [adding, other]) part.hidden = !now.on;
            for (const part of [forget, take]) part.hidden = !now.memories.length;
            list.replaceChildren(...now.memories.map(item));
            if (now.on && !now.memories.length) list.append(h('li', { class: 'memory-none' }, 'Nothing yet.'));
        }

        const dialog = h('dialog', { class: 'chat-dialog memory-dialog', 'aria-labelledby': 'memory-title', close: () => dialog.remove() },
            h('h2', { id: 'memory-title' }, 'What the assistant remembers'),
            h('p', {}, 'Only you see this, and it is used in this workspace only. It never trains a model.'),
            line, refused, adding, list, status, other,
            h('div', { class: 'chat-dialog-buttons' }, forget, take, button('Close', () => dialog.close())));
        show();
        document.body.append(dialog);
        dialog.showModal();
        (now.on ? input : tick).focus();
    }

    // -------------------------------------------------------------------------
    // Under an answer
    // -------------------------------------------------------------------------
    function used(ids, workspace) {
        if (!ids?.length) return null;
        const list = h('ul', {});
        const read = async () => {
            if (!el.open) return;
            try {
                const there = new Map((await call('GET', '', undefined, workspace)).memories.map((m) => [m.memory_id, m.text]));
                const left = ids.filter((id) => there.has(id));
                list.replaceChildren(...left.map((id) => h('li', {}, there.get(id))),
                    ids.length > left.length ? h('li', {}, `${count(ids.length - left.length, 'was', 'were')} forgotten since.`) : '');
            } catch (e) { list.replaceChildren(h('li', {}, `It can’t be shown now: ${e.message}.`)); }
        };
        const el = h('details', { class: 'memory-used', toggle: read },
            h('summary', {}, `🧠 The model knew ${count(ids.length, 'thing', 'things')} from your memory`), list);
        return el;
    }

    if (document.body.dataset.user) entry.addEventListener('click', () => open());
    root.Memory = Object.freeze({ load, isOn, open, used });
}(window));
