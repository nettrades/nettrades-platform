// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/projects.js
// PURPOSE:
//   Projects in the chat (#281): a few people of a workspace work on something
//   together, with instructions for the model and documents of their own. The
//   Coordinator keeps them (src/core/projects.py) and decides who may do what;
//   this only leaves out the buttons that it would refuse.
//
//     Projects.load(workspace, me)        whether there are projects here, for
//                                         somebody who is signed in; me is their ID
//     Projects.open({ use, read })        the dialog: one's projects, and in each
//                                         its documents, one's chats and its
//                                         people. use(id) begins a chat in one,
//                                         read(chat) opens one of the chats
//     Projects.show(chat, { agents, leave })   above the field for the question:
//                                         which project the chat is in
//     await Projects.choose(chat)         asks for the project that a chat goes
//                                         into: its ID, null for none, undefined
//                                         when the person closed the question
//     Projects.isThere()                  whether to offer that
//
//   Texts are set as text (dom.js), never read as HTML.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, Conversations, DocumentsList */

(function (root) {
    'use strict';

    const NOT_YOURS = 'A project that you aren\'t in any more';
    const entry = document.getElementById('projects-open');
    const place = document.getElementById('project-here');
    const names = new Map(); // ID of a project -> its name; null: not one of theirs
    let here; // the workspace
    let me; // the ID of the person
    let loads = 0;

    const call = (method, path = '', body, workspace = here) => Conversations.call(method, path, body, workspace, 'projects');
    const button = (text, click, look = '', more = {}) => h('button', { type: 'button', class: look, click, ...more }, text);

    /** Puts these into an element, in place of what was in it. What is false or empty is left out. */
    const fill = (el, ...inside) => el.replaceChildren(...inside.filter(Boolean));

    async function load(workspace, person = me) {
        here = workspace;
        me = person;
        const mine = ++loads;
        let there = false;
        try {
            const found = await call('GET', '?limit=100');
            found.projects.forEach((p) => names.set(p.project_id, p.name));
            there = true;
        } catch { /* the chat works without them */ }
        if (mine === loads) entry.hidden = !there;
    }

    // -------------------------------------------------------------------------
    // In the chat
    // -------------------------------------------------------------------------
    let shown = 0;

    /** chat: { project, workspace }. agents: whether they answer, who don't use projects yet. */
    async function show(chat, { agents, leave }) {
        const turn = ++shown;
        const id = chat?.project;
        place.hidden = !id;
        if (!id) return;
        const draw = () => {
            const name = names.get(id);
            const text = name === null ? `${NOT_YOURS}. Take this chat out of it to go on.` : `${name || 'A project'}${agents ? ' (the agents don\'t use it yet)' : ''}`;
            place.replaceChildren(h('span', { title: text }, `📁 ${text}`), button('✕', leave, '', { title: 'Take this chat out of the project', 'aria-label': `Take this chat out of ${name || 'the project'}` }));
        };
        draw();
        if (names.has(id)) return;
        // One of another workspace, or one that they have been taken out of.
        try { names.set(id, (await call('GET', `/${id}`, undefined, chat.workspace)).name); } catch (e) {
            if (e.status !== 404) return; // it is tried again
            names.set(id, null);
        }
        if (turn === shown) draw();
    }

    /** All of a person's projects in one workspace. */
    async function mine(workspace) {
        const all = [];
        for (let before = ''; ;) {
            const found = await call('GET', `?limit=100${before}`, undefined, workspace);
            all.push(...found.projects);
            if (!found.next) return all;
            before = `&before=${found.next}`;
        }
    }

    async function choose(chat) {
        const all = await mine(chat.workspace);
        all.forEach((p) => names.set(p.project_id, p.name));
        const choice = h('select', { 'aria-label': 'Project' }, h('option', { value: '' }, 'No project'), all.map((p) => h('option', { value: p.project_id }, p.name)));
        choice.value = names.get(chat.project) ? chat.project : '';
        return new Promise((resolve) => {
            let chosen;
            const dialog = h('dialog', { class: 'chat-dialog projects-choose', close: () => { dialog.remove(); resolve(chosen); } },
                h('form', { method: 'dialog', submit: () => { chosen = choice.value || null; } },
                    h('p', {}, `Which project does “${chat.title}” belong to? Its answers then use the instructions and the documents of the project. Only you can read the chat.`),
                    choice,
                    h('div', { class: 'chat-dialog-buttons' }, button('Cancel', () => dialog.close()), h('button', { type: 'submit', class: 'main' }, 'Save'))));
            document.body.append(dialog);
            dialog.showModal();
        });
    }

    // -------------------------------------------------------------------------
    // The dialog
    // -------------------------------------------------------------------------
    function open({ use, read }) {
        document.querySelector('.projects-dialog')?.remove();
        const title = h('h2', { id: 'projects-title' });
        const body = h('div', {});
        const status = h('p', { role: 'status', class: 'assistants-status' });
        const buttons = h('div', { class: 'chat-dialog-buttons' });
        const say = (what, bad = false) => { status.textContent = what; status.classList.toggle('failed', bad); };
        /** Does something. False, and why, when it can't be done. */
        const act = async (what) => {
            try { return (await what()) ?? true; } catch (e) { say(`Not done: ${e.message}.`, true); return false; }
        };
        /** Something that comes page by page: { element, next }. */
        const paged = (get, none) => {
            const rows = h('ul', { class: 'assistants-list' });
            const more = button('Show more', () => next(), '', { hidden: '' });
            let before = '';
            async function next() {
                const found = await act(() => get(before));
                if (!found) return;
                rows.append(...found.rows);
                before = `&before=${encodeURIComponent(found.next)}`;
                more.hidden = !found.next;
                if (!rows.children.length) rows.append(h('li', { class: 'assistants-none' }, none));
            }
            return { element: h('div', {}, rows, more), next };
        };

        // ─── The list ───
        const row = (p) => h('li', {},
            h('div', {}, h('strong', {}, p.name), p.about && h('span', {}, p.about), h('small', {}, p.role === 'manager' ? 'You manage it' : 'You are a member')),
            h('div', { class: 'assistants-do' }, button('Open', () => one(p.project_id), 'main', { 'aria-label': `Open ${p.name}` })));

        async function list(done = '') {
            title.textContent = 'Projects';
            const all = paged(async (before) => {
                const found = await call('GET', `?limit=50${before}`);
                found.projects.forEach((p) => names.set(p.project_id, p.name));
                return { rows: found.projects.map(row), next: found.next };
            }, 'You are in no project of this workspace yet.');
            const left = h('div', {});
            body.replaceChildren(h('p', {}, 'A project is for a few people who work on something together. It has instructions for the model and documents of its own. Nobody else sees what is in it.'), all.element, left);
            buttons.replaceChildren(button('Close', () => dialog.close()), button('Make a project', () => edit(), 'main'));
            say(done);
            await all.next();
            if (document.body.dataset.admin) await unmanaged(left);
        }

        /** For an administrator: the projects whose managers are all gone. The name and how many are in it is all they see. */
        async function unmanaged(where) {
            let found;
            try { found = (await call('GET', '/without-manager')).projects; } catch { return; } // for administrators of the organisation only
            if (!found.length) return;
            where.replaceChildren(h('h3', {}, 'Without a manager'), h('p', {}, 'The accounts of their managers are closed. Manage one yourself to name somebody else, or delete it. When you manage it, you see what is in it, and its people see that.'),
                h('ul', { class: 'assistants-list' }, found.map((p) => h('li', {},
                    h('div', {}, h('strong', {}, p.name), h('small', {}, `${p.members} ${p.members === 1 ? 'member' : 'members'}`)),
                    h('div', { class: 'assistants-do' },
                        button('Manage it', async () => { if (await act(() => call('PUT', `/${p.project_id}/members/${me}`, { role: 'manager' }))) one(p.project_id, 'You manage it now. Its members can see that.'); }, '', { 'aria-label': `Manage ${p.name}` }),
                        button('Delete', () => remove(p), '', { 'aria-label': `Delete ${p.name}` }))))));
        }

        async function remove(p) {
            if (!await Conversations.sure(`Delete “${p.name}” with its instructions and all its documents? Nobody in it can use it any more, and it can't be brought back. The chats stay with the people they belong to.`, 'Delete')) return;
            if (!await act(() => call('DELETE', `/${p.project_id}`))) return;
            names.set(p.project_id, null);
            list('Deleted.');
        }

        // ─── One of them ───
        async function one(id, done = '') {
            const p = await act(() => call('GET', `/${id}`));
            if (!p) return;
            names.set(id, p.name);
            const manages = p.role === 'manager';
            title.textContent = `📁 ${p.name}`;
            const documents = DocumentsList({
                workspace: () => here,
                project: id,
                about: 'Every answer in this project can use them. Only its people can open them.',
                none: 'There are no documents in this project yet.',
            });
            const chats = paged(async (before) => {
                const found = await Conversations.call('GET', `?limit=20&project=${id}${before}`, undefined, here);
                return { rows: found.conversations.map((c) => h('li', {}, button(c.title || 'New chat', () => { dialog.close(); read(c); }, 'projects-chat'))), next: found.next };
            }, 'You have no chats in it yet.');
            const people = h('div', {});
            fill(body,
                p.about && h('p', {}, p.about),
                p.instructions && h('details', {}, h('summary', {}, 'Instructions for the model'), h('p', { class: 'projects-instructions' }, p.instructions)),
                h('h3', {}, 'Documents'), documents.element,
                h('h3', {}, 'Your chats'), h('p', {}, 'Only you can read them. The others in the project have their own.'), chats.element,
                h('h3', {}, 'People'), people);
            fill(buttons, button('Back', () => list()),
                manages && button('Delete', () => remove(p)),
                manages && button('Change', () => edit(p)),
                button('New chat in this project', () => { dialog.close(); use(id); }, 'main'));
            say(done);
            await Promise.all([documents.show(), chats.next(), showPeople(people, p)]);
        }

        /** Who is in it. A manager adds people, takes them out and says who else manages it. */
        async function showPeople(where, p) {
            const found = await act(() => call('GET', `/${p.project_id}/members`));
            if (!found) return;
            const manages = p.role === 'manager';
            const again = async (what, done) => { if (await act(what)) { say(done); await showPeople(where, p); } };
            const at = (m) => `/${p.project_id}/members/${m.principal_id}`;
            const put = (m, role, done) => again(() => call('PUT', at(m), { role }), done);
            const rows = found.members.map((m) => {
                const own = m.principal_id === me;
                const other = m.role === 'manager' ? 'member' : 'manager';
                return h('li', {},
                    h('div', {}, h('strong', {}, own ? `${m.name} (you)` : m.name), h('small', {}, `${m.role === 'manager' ? 'Manages the project' : 'Member'}${m.closed ? ' · the account is closed' : ''}`)),
                    h('div', { class: 'assistants-do' },
                        manages && !own && button(m.role === 'manager' ? 'Make a member' : 'Make a manager', () => put(m, other, `${m.name} is a ${other} now.`), '', { 'aria-label': `Make ${m.name} a ${other}` }),
                        manages && !own && button('Take out', async () => {
                            if (!await Conversations.sure(`Take ${m.name} out of “${p.name}”? They can't open it or its documents any more. What they added stays.`, 'Take out')) return;
                            await again(() => call('DELETE', at(m)), `${m.name} isn't in the project any more.`);
                        }, '', { 'aria-label': `Take out ${m.name}` }),
                        own && button('Leave', async () => {
                            if (!await Conversations.sure(`Leave “${p.name}”? You can't open it or its documents any more, until a manager adds you again. You keep your chats.`, 'Leave')) return;
                            if (await act(() => call('DELETE', at(m)))) { names.set(p.project_id, null); list('You left the project.'); }
                        }, '', { 'aria-label': 'Leave the project' })));
            });
            where.replaceChildren(h('ul', { class: 'assistants-list projects-people' }, rows));
            if (manages) where.append(adding(p, (m) => put(m, 'member', `${m.name} is in the project now.`)));
        }

        /** The field that finds people of the workspace to add. */
        function adding(p, add) {
            const found = h('ul', { class: 'assistants-list projects-found' });
            let turn = 0;
            const search = h('input', { type: 'search', maxlength: 200, placeholder: 'A part of the name', input: () => {
                const text = search.value.trim();
                const now = ++turn;
                setTimeout(async () => {
                    if (now !== turn) return; // they are still typing
                    if (!text) { found.replaceChildren(); return; }
                    const answer = await act(() => call('GET', `/${p.project_id}/people?text=${encodeURIComponent(text)}`));
                    if (!answer || now !== turn) return;
                    found.replaceChildren(...answer.people.map((m) => h('li', {}, h('span', {}, m.name), button('Add', () => add(m), '', { 'aria-label': `Add ${m.name}` }))));
                    if (!answer.people.length) found.append(h('li', { class: 'assistants-none' }, 'Nobody else of this workspace has that in their name.'));
                }, 250);
            } });
            return h('div', {}, h('label', {}, h('span', {}, 'Add somebody of this workspace'), search), found);
        }

        // ─── What it says ───
        const field = (label, input, hint) => h('label', {}, h('span', {}, label), hint && h('small', {}, hint), input);

        function edit(p) {
            title.textContent = p ? `Change “${p.name}”` : 'Make a project';
            const name = h('input', { type: 'text', maxlength: 80, required: true, value: p?.name || '', placeholder: 'For example: Move to the new office' });
            const about = h('input', { type: 'text', maxlength: 300, value: p?.about || '' });
            const instructions = h('textarea', { rows: 8, maxlength: 20000, placeholder: 'For example: We move in June. Answer with dates and who is responsible. Our budget is in “Budget.xlsx”.' });
            instructions.value = p?.instructions || '';
            const save = h('button', { type: 'submit', class: 'main', form: 'projects-form' }, 'Save');
            body.replaceChildren(h('form', { id: 'projects-form', submit: async (e) => {
                e.preventDefault();
                const says = { name: name.value, about: about.value, instructions: instructions.value };
                save.disabled = true;
                const saved = await act(() => (p ? call('PUT', `/${p.project_id}`, { ...says, version: p.version }) : call('POST', '', says)));
                save.disabled = false;
                if (saved) one(saved.project_id, p ? 'Saved. It counts from the next question on.' : 'It is there. Add its documents and its people.');
            } },
            field('Name', name),
            field('What it is about', about, 'One sentence, for the people in it.'),
            field('Instructions for the model', instructions, 'What it should know and how it should answer, in every chat of the project. Everybody in the project can read this, so write no passwords.')));
            buttons.replaceChildren(button('Back', () => (p ? one(p.project_id) : list())), save);
            say('');
            name.focus();
        }

        const dialog = h('dialog', { class: 'chat-dialog assistants-dialog projects-dialog', 'aria-labelledby': 'projects-title', close: () => dialog.remove() }, title, body, status, buttons);
        document.body.append(dialog);
        dialog.showModal();
        list();
    }

    root.Projects = Object.freeze({ load, open, show, choose, isThere: () => !entry.hidden });
}(window));
