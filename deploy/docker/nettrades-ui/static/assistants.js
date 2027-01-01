// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/assistants.js
// PURPOSE:
//   Agent Studio in the chat (#288): the assistants that people build without
//   code. The Coordinator keeps them (src/core/assistants.py), for one
//   workspace.
//
//     Assistants.load(workspace)          whether there are any to show, for
//                                         somebody who is signed in
//     Assistants.open({ use })            the dialog: one's own and the shared
//                                         ones, to use, build, change, share, go
//                                         back to an earlier version of, save
//                                         as a file, add from one, or delete.
//                                         An administrator offers one version of
//                                         a shared one to the whole organisation.
//                                         use(assistant) begins a chat
//     Assistants.show(assistant, { leave, ask })   which one the conversation on
//                                         the screen is with, above the field for
//                                         the question, and the questions to begin
//                                         with in an empty chat
//
//   Texts are set as text (dom.js), never read as HTML.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, Conversations, AssistantChecks */

(function (root) {
    'use strict';

    const MOST_STARTERS = 6; // as the Coordinator has it
    const entry = document.getElementById('assistants-open');
    const asked = document.getElementById('assistant-asked');
    const empty = document.getElementById('empty-state');
    const [heading, about, chips] = ['h2', 'p', '.chips'].map((x) => empty.querySelector(x));
    const usual = [heading.textContent, about.textContent, [...chips.children]];
    let here; // the workspace
    let loads = 0;
    let isShown = false; // instead of what an empty chat usually says

    const call = (method, path = '', body) => Conversations.call(method, path, body, here, 'studio/assistants');
    const button = (text, click, look = '', more = {}) => h('button', { type: 'button', class: look, click, ...more }, text);
    /** A request that sends or gets a file. Conversations.call is for JSON. */
    async function transfer(path, file) {
        let r;
        try {
            r = await fetch(`/ui/conversations/studio/assistants${path}`, { method: file ? 'POST' : 'GET', headers: here ? { 'X-NETTRADES-Workspace': here } : {}, body: file });
        } catch { throw new Error('the connection was lost'); }
        if (r.ok) return r;
        const { detail } = await r.json().catch(() => ({}));
        throw new Error(typeof detail === 'string' ? detail : `HTTP ${r.status}`);
    }
    const offered = () => [...document.querySelectorAll('#model-select option')].filter((o) => o.value.startsWith('model:')).map((o) => o.value.slice('model:'.length));
    const day = (at) => new Date(at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });

    async function load(workspace) {
        here = workspace;
        const mine = ++loads;
        let there = false;
        try { await call('GET', '?limit=1'); there = true; } catch { /* the chat works without them */ }
        if (mine === loads) entry.hidden = !there;
    }

    // -------------------------------------------------------------------------
    // In the chat
    // -------------------------------------------------------------------------
    function show(one, { leave, ask }) {
        asked.hidden = !one;
        asked.replaceChildren(...(one ? [h('span', {}, `🧩 ${one.name}`), button('✕', leave, '', { title: 'Go on without this assistant', 'aria-label': `Go on without ${one.name}` })] : []));
        if (!one && !isShown) return;
        isShown = Boolean(one);
        heading.textContent = one ? one.name : usual[0];
        about.textContent = one ? one.about || 'Ask your first question.' : usual[1];
        chips.replaceChildren(...(one ? (one.starters || []).map((s) => button(s, () => ask(s), 'chip')) : usual[2]));
    }

    // -------------------------------------------------------------------------
    // The dialog
    // -------------------------------------------------------------------------
    function open({ use }) {
        document.querySelector('.assistants-dialog')?.remove();
        const title = h('h2', { id: 'assistants-title' });
        const body = h('div', {});
        const status = h('p', { role: 'status', class: 'assistants-status' });
        const buttons = h('div', { class: 'chat-dialog-buttons' });
        const say = (what, bad = false) => { status.textContent = what; status.classList.toggle('failed', bad); };
        /** Does something. False, and why, when it can't be done. */
        const act = async (what) => {
            try { return (await what()) ?? true; } catch (e) { say(`Not done: ${e.message}.`, true); return false; }
        };

        // ─── The list ───
        const administers = Boolean(document.body.dataset.admin);
        /** Whose it is, and who has it. */
        function whose(a) {
            const by = a.owner_name || 'somebody who left';
            if (!a.here) return `For everybody in the organisation, by ${a.mine ? 'you' : by}`;
            const who = a.mine ? (a.shared === 'workspace' ? 'Yours, shared with this workspace' : 'Only you see it') : `Shared by ${by}`;
            if (!a.offered) return who;
            return `${who}, and with everybody in the organisation${a.offered === a.version ? '' : ` in version ${a.offered}`}`;
        }
        /** The buttons for everybody in the organisation: to offer the version in use, and to take it back. */
        const forEverybody = (a) => [
            administers && a.here && a.shared === 'workspace' && a.offered !== a.version && button(a.offered ? `Offer version ${a.version} to everybody` : 'Offer to everybody', async () => {
                if (!await Conversations.sure(`Offer “${a.name}” to everybody in the organisation? They can use it and read its instructions, in every workspace. They get version ${a.version}: a later one only after you have offered it too.`, 'Offer')) return;
                if (await act(() => call('PUT', `/${a.assistant_id}/offer`, { version: a.version }))) list('Everybody in the organisation can use it now.');
            }, '', { 'aria-label': `Offer ${a.name} to everybody` }),
            a.offered && (administers || (a.mine && a.here)) && button('Only for its workspace', async () => {
                if (!await Conversations.sure(`Take “${a.name}” back? Only the workspace that it belongs to can use it then.`, 'Take back')) return;
                if (await act(() => call('DELETE', `/${a.assistant_id}/offer`))) list('Only its own workspace can use it now.');
            }, '', { 'aria-label': `Take ${a.name} back` })];

        const mayDelete = (a) => a.here && (a.mine || administers);
        function row(a) {
            const shared = a.shared === 'workspace';
            const own = a.mine && a.here;
            return h('li', {},
                h('div', {}, h('strong', {}, a.name), a.about && h('span', {}, a.about), h('small', {}, [whose(a), a.model && `answers with ${a.model}`, own && a.latest > a.version && `version ${a.latest} waits for its checks`].filter(Boolean).join(' · '))),
                h('div', { class: 'assistants-do' },
                    button('Use', () => { dialog.close(); use({ id: a.assistant_id, name: a.name, about: a.about, starters: a.starters }); }, 'main', { 'aria-label': `Use ${a.name}` }),
                    own && a.latest > a.version && button('Checks', () => showChecks(a.assistant_id, a.latest), '', { 'aria-label': `Checks of ${a.name}` }),
                    own && button('Change', () => edit(a.assistant_id), '', { 'aria-label': `Change ${a.name}` }),
                    own && button(shared ? 'Stop sharing' : 'Share', async () => {
                        if (!shared && !await Conversations.sure(`Share “${a.name}”? Everybody in this workspace can then use it and read its instructions.`, 'Share')) return;
                        if (await act(() => call('PUT', `/${a.assistant_id}/sharing`, { shared: shared ? 'private' : 'workspace' }))) list(shared ? 'Only you see it now.' : 'Everybody in this workspace can use it now.');
                    }, '', { 'aria-label': `${shared ? 'Stop sharing' : 'Share'} ${a.name}` }),
                    forEverybody(a),
                    button('Save as a file', () => save(a), '', { 'aria-label': `Save ${a.name} as a file` }),
                    mayDelete(a) && button('Delete', async () => {
                        if (!await Conversations.sure(`Delete “${a.name}” with all its versions?${a.offered ? ' Nobody in the organisation can use it any more.' : shared ? ' Nobody in this workspace can use it any more.' : ''} It can't be brought back.`, 'Delete')) return;
                        if (await act(() => call('DELETE', `/${a.assistant_id}`))) list('Deleted.');
                    }, '', { 'aria-label': `Delete ${a.name}` })));
        }

        async function list(done = '') {
            title.textContent = 'Assistants';
            const rows = h('ul', { class: 'assistants-list' });
            const more = button('Show more', () => next());
            let before = '';
            async function next() {
                const found = await act(() => call('GET', `?limit=50${before}`));
                if (!found) return;
                rows.append(...found.assistants.map(row));
                before = `&before=${found.next}`;
                more.hidden = !found.next;
                if (!rows.children.length) rows.append(h('li', { class: 'assistants-none' }, 'There are none in this workspace yet.'));
            }
            more.hidden = true;
            body.replaceChildren(h('p', {}, 'An assistant knows from the start what you want: how to answer, with which model, and from which documents. Build one for work that comes again.'), rows, more);
            buttons.replaceChildren(button('Close', () => dialog.close()), button('Add from a file', choose), button('Build an assistant', () => edit(), 'main'));
            say(done);
            await next();
        }

        // ─── As a file ───
        async function save(a) {
            const r = await act(() => transfer(`/${a.assistant_id}/file`));
            if (!r) return;
            const url = URL.createObjectURL(await r.blob());
            const name = /filename="([^"]+)"/.exec(r.headers.get('content-disposition') || '')?.[1] || 'assistant.nettrades.zip';
            h('a', { href: url, download: name }).click();
            setTimeout(() => URL.revokeObjectURL(url), 60_000);
            say(`Saved as ${name}. It holds the instructions, and no documents and no chats. It is signed with the key ${r.headers.get('x-nettrades-key')}. Whoever gets it sees the same key when nothing was changed.`);
        }

        function choose() {
            const input = h('input', { type: 'file', accept: '.zip', change: () => { if (input.files[0]) look(input.files[0]); } });
            input.click();
        }

        const SIGNED = new Map([[true, 'It was saved here'], [false, 'It comes from another Coordinator'], [null, 'Whether it was saved here can\'t be said right now']]);
        /** What is in a file, before it is added. */
        async function look(file) {
            say('');
            const found = await act(async () => (await transfer('/from-file/look', file)).json());
            if (!found) return;
            const a = found.assistant;
            const noModel = Boolean(a.model) && !offered().includes(a.model);
            const part = (label, text) => [h('dt', {}, label), h('dd', {}, text)];
            title.textContent = `Add “${a.name}”?`;
            const add = button('Add it', async () => {
                add.disabled = true;
                const done = await act(async () => (await transfer(`/from-file${noModel ? '?keep_model=false' : ''}`, file)).json());
                add.disabled = false;
                if (done) list('It is added. Only you see it until you share it.');
            }, 'main');
            body.replaceChildren(h('dl', { class: 'assistants-look' },
                a.about && part('What it is for', a.about),
                part('Instructions', a.instructions),
                a.starters.length && part('Questions to begin with', a.starters.join('\n')),
                a.model && part('Model', noModel ? `${a.model}. It isn't offered here, so the one that is chosen in the chat answers` : a.model),
                found.documents !== 'none' && part('Documents', 'It answered from documents. They are not in the file: choose yours after you have added it'),
                part('Signed', `${SIGNED.get(found.from_here)}. Nothing in it was changed since it was signed with the key ${found.key}${found.from_here ? '' : '. Ask whoever gave it to you whether they saw the same key'}`)));
            buttons.replaceChildren(button('Back', () => list()), add);
            add.focus();
        }

        // ─── One of them ───
        const field = (label, input, hint) => h('label', {}, h('span', {}, label), hint && h('small', {}, hint), input);

        /** Which documents it answers from: none, all, or some of them. */
        function documentsField(now) {
            const named = new Set(now?.file_ids || []);
            const seen = new Set();
            const choice = h('select', { change: () => show() },
                [['none', 'None'], ['all', 'All documents of this workspace'], ['some', 'Only these documents']].map(([value, text]) => h('option', { value }, text)));
            choice.value = !now ? 'none' : now.file_ids ? 'some' : 'all';
            const boxes = h('div', { class: 'assistants-documents' });
            const more = button('Show more', () => next());
            let before = null;
            const tick = (id, name) => {
                const box = h('input', { type: 'checkbox', change: () => (box.checked ? named.add(id) : named.delete(id)) });
                box.checked = named.has(id);
                return h('label', {}, box, name);
            };
            async function next() {
                const url = `/ui/documents/documents?limit=50${before ? `&before=${encodeURIComponent(before)}` : ''}`;
                const found = await act(async () => {
                    const r = await fetch(url, { headers: here ? { 'X-NETTRADES-Workspace': here } : {} });
                    if (!r.ok) throw new Error(`the documents can't be read (HTTP ${r.status})`);
                    return r.json();
                });
                if (!found) return;
                boxes.append(...found.documents.map((d) => tick(d.file_id, d.name)));
                found.documents.forEach((d) => seen.add(d.file_id));
                before = found.next;
                more.hidden = !before;
                // So that the person can take it out.
                if (!before) boxes.append(...[...named].filter((n) => !seen.has(n)).map((n) => tick(n, 'A document that was deleted')));
                if (!boxes.children.length) boxes.append(h('p', {}, 'There are no documents in this workspace yet. Add some under 📚 Documents.'));
            }
            const some = h('div', {}, boxes, more);
            function show() {
                some.hidden = choice.value !== 'some';
                if (!some.hidden && !boxes.children.length) next();
            }
            show();
            return {
                element: h('div', {}, field('Answers from documents', choice, 'Each answer then names the passages it comes from. Whoever asks gets only what they may read themselves.'), some),
                value: () => ({ none: null, all: {}, some: { file_ids: [...named] } })[choice.value],
                isEmpty: () => choice.value === 'some' && !named.size,
                limit: now?.limit,
            };
        }

        function modelField(now) {
            // The menu of the chat has what the administrator offers.
            const names = offered();
            if (now && !names.includes(now)) names.push(now);
            const select = h('select', {}, h('option', { value: '' }, 'The one that is chosen in the chat'), names.map((id) => h('option', { value: id }, id)));
            select.value = now || '';
            return select;
        }

        /** Its earlier versions, read when somebody opens them. */
        function versionsOf(a) {
            const rows = h('ul', { class: 'assistants-list' });
            const part = h('details', { toggle: async () => {
                if (!part.open || rows.children.length) return;
                const found = await act(() => call('GET', `/${a.assistant_id}/versions`));
                if (!found) return;
                rows.replaceChildren(...found.versions.map((v) => h('li', {},
                    h('span', {}, `Version ${v.version}, ${day(v.made_at)}`),
                    v.version === a.in_use ? h('small', {}, 'in use') : button('Go back to this', async () => {
                        const done = await act(() => call('POST', `/${a.assistant_id}/versions/${v.version}/restore`, { version: a.latest }));
                        if (done && done.in_use !== done.version) showChecks(a.assistant_id, done.version, true);
                        else if (done) edit(a.assistant_id, `It is as it was in version ${v.version} again. That is version ${done.version}.`);
                    }, '', { 'aria-label': `Go back to version ${v.version}` }))));
            } }, h('summary', {}, 'Earlier versions'), rows);
            return part;
        }

        /** How the checks of a version went. now: asks them at once. */
        async function showChecks(id, version, now = false) {
            const one = await act(() => call('GET', `/${id}?version=${version}`));
            if (!one) return;
            const found = AssistantChecks.results(one, { call, say, goOn: () => dialog.isConnected && body.contains(found.element) });
            const go = button('Ask them now', async () => { go.disabled = true; await found.run(); go.disabled = false; }, 'main');
            title.textContent = `Checks of “${one.name}”, version ${version}`;
            body.replaceChildren(found.element);
            buttons.replaceChildren(button('Back', () => list()), button('Change', () => edit(id)), go);
            say(one.in_use === version ? '' : `Version ${one.in_use} goes on answering until all have passed.`);
            if (now) go.click();
        }

        async function edit(id, done = '') {
            let a = id ? await act(() => call('GET', `/${id}`)) : {};
            // What waits for its checks is what the person changed last.
            if (a && a.latest > a.in_use) a = await act(() => call('GET', `/${id}?version=${a.latest}`));
            if (!a) return;
            title.textContent = id ? `Change “${a.name}”` : 'Build an assistant';
            const name = h('input', { type: 'text', maxlength: 80, required: true, value: a.name || '', placeholder: 'For example: Letter writer' });
            const line = h('input', { type: 'text', maxlength: 300, value: a.about || '' });
            const instructions = h('textarea', { rows: 8, maxlength: 20000, required: true, placeholder: 'For example: You write letters for our customer service. Be friendly and brief. Ask for the order number if it is missing.' });
            instructions.value = a.instructions || '';
            const starters = h('textarea', { rows: 3 });
            starters.value = (a.starters || []).join('\n');
            const model = modelField(a.model);
            const documents = documentsField(a.documents);
            const checks = AssistantChecks.field(a.checks || []);
            const save = h('button', { type: 'submit', class: 'main', form: 'assistants-form' }, 'Save');
            const form = h('form', { id: 'assistants-form', submit: async (e) => {
                e.preventDefault();
                const questions = starters.value.split('\n').map((s) => s.trim()).filter(Boolean);
                if (questions.length > MOST_STARTERS) { say(`There can be ${MOST_STARTERS} questions to begin with.`, true); return; }
                if (documents.isEmpty()) { say('Choose at least one document, or “None”.', true); return; }
                const wanted = documents.value();
                const definition = {
                    name: name.value, about: line.value, instructions: instructions.value, starters: questions, model: model.value || null,
                    documents: wanted && { ...wanted, ...(documents.limit && { limit: documents.limit }) },
                    checks: checks.value(),
                };
                save.disabled = true;
                const saved = await act(() => (id ? call('PUT', `/${id}`, { ...definition, version: a.latest }) : call('POST', '', definition)));
                save.disabled = false;
                if (saved && definition.checks.length) showChecks(id || saved.assistant_id, saved.version, true);
                else if (saved) list(id ? `Saved as version ${saved.version}.` : 'It is built. Only you see it until you share it.');
            } },
            field('Name', name),
            field('What it is for', line, 'One sentence, for whoever sees it in the list.'),
            field('Instructions', instructions, 'What it should do, how it should answer, and what it must not do. Write it as you would to a new colleague. No passwords: whoever can use it can read this.'),
            field('Questions to begin with', starters, `Up to ${MOST_STARTERS}, one on each line.`),
            field('Model', model),
            documents.element,
            checks.element);
            body.replaceChildren(form, id ? versionsOf(a) : '');
            buttons.replaceChildren(button('Back', () => list()), save);
            say(done);
            name.focus();
        }

        const dialog = h('dialog', { class: 'chat-dialog assistants-dialog', 'aria-labelledby': 'assistants-title', close: () => dialog.remove() }, title, body, status, buttons);
        document.body.append(dialog);
        dialog.showModal();
        list();
    }

    root.Assistants = Object.freeze({ load, open, show });
}(window));
