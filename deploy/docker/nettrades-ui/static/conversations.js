// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/conversations.js
// PURPOSE:
//   Where the conversations of the chat (chat.js) are kept (#643): on the
//   Coordinator, for somebody who is signed in, so they go on with them on any
//   computer. Otherwise in this browser, and the page says so.
//
//     await Conversations.call('GET', '')         the Coordinator's answer; what
//                                                 is another part (memory.js)
//     Conversations.read(message)                 a stored message, as chat.js
//                                                 has it
//     Conversations.question(messages)            the last question, as the
//                                                 Coordinator wants it: only
//                                                 what is new, and where
//     Conversations.browser.read(), .keep(list)   what this browser keeps
//     await Conversations.sure(text, button)      asks before something is
//                                                 deleted
//     Conversations.sidebar({...})                the list, the search in it,
//                                                 and what can be done with one
//
//   Texts are set as text (dom.js), never read as HTML.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    /** One request to the Coordinator, which the app passes on (app/conversations.py). Throws an Error for a person. */
    async function call(method, path, body, workspace, what = 'conversations') {
        let r;
        try {
            r = await fetch(`/ui/conversations/${what}${path}`, {
                method,
                headers: { 'Content-Type': 'application/json', ...(workspace && { 'X-NETTRADES-Workspace': workspace }) },
                body: body === undefined ? undefined : JSON.stringify(body),
            });
        } catch { throw new Error('the connection was lost'); }
        if (r.status === 204) return null;
        const data = await r.json().catch(() => ({}));
        if (r.ok) return data;
        const said = r.status === 401 ? 'you are not signed in any more' : data.detail || data.error?.message;
        throw Object.assign(new Error(typeof said === 'string' ? said : `HTTP ${r.status}`), { status: r.status });
    }

    // -------------------------------------------------------------------------
    // Messages
    // -------------------------------------------------------------------------
    const CUT_OFF = 'The answer is cut off here: this conversation is as long as the model can follow. Start a new chat to go on.';

    function noteOf(m) {
        if (m.state === 'writing') return 'This answer is still being written.';
        if (m.state === 'stopped') return 'Stopped';
        if (m.state === 'failed') return m.content ? 'The answer stopped here.' : 'No answer.';
        return m.finish_reason === 'length' ? CUT_OFF : undefined;
    }

    function read(m) {
        const { files, state, finish_reason: _, parent, created_at: at, ...rest } = m;
        return {
            ...rest,
            parent,
            at,
            writing: state === 'writing',
            attachments: (files || []).map((name) => ({ name })),
            ...(m.role === 'assistant' && { note: noteOf(m) }),
        };
    }

    /** What a file in a question holds, out of the parts of the question. */
    function attachments(whole) {
        const names = whole.files || [];
        const parts = names.length ? whole.content.slice(-names.length) : [];
        return parts.map((p, i) => ({
            name: names[i],
            ...(p.type === 'image_url' ? { dataUrl: p.image_url.url } : { text: p.text.slice(`File: ${names[i]}\n`.length) }),
        }));
    }

    /** What a message says and the files with it, as parts of a question. */
    function partsOf(m) {
        const files = (m.attachments || []).map((a) => (a.dataUrl
            ? { type: 'image_url', image_url: { url: a.dataUrl } }
            : a.text && { type: 'text', text: `File: ${a.name}\n${a.text}` }));
        return [m.content && { type: 'text', text: m.content }, ...files].filter(Boolean);
    }

    /** messages: the conversation up to a question without an answer. */
    function question(messages) {
        const asked = messages.at(-1);
        if (asked.number) return { messages: [], conversation: { parent: asked.number } };
        const files = (asked.attachments || []).map((a) => a.name);
        const parts = partsOf(asked);
        return {
            messages: [{ role: 'user', content: files.length ? parts : asked.content }],
            conversation: { parent: messages.at(-2)?.number || 0, ...(files.length && { files }) },
        };
    }

    // -------------------------------------------------------------------------
    // This browser
    // -------------------------------------------------------------------------
    const KEPT = 'nettrades-conv';
    const browser = {
        read() {
            try { return JSON.parse(localStorage.getItem(KEPT) || '[]'); } catch { return []; }
        },
        /** Without what is in the files: a few pictures would fill the room a site gets. False: there is no room. */
        keep(list) {
            const withoutFiles = (key, value) => (key === 'dataUrl' || key === 'text' ? undefined : value);
            try {
                if (list.length) localStorage.setItem(KEPT, JSON.stringify(list, withoutFiles));
                else localStorage.removeItem(KEPT);
                return true;
            } catch { return false; }
        },
    };

    /** The conversations that this browser kept before there was a place on the Coordinator. */
    const left = () => browser.read().filter((c) => c.messages.some((m) => m.content));

    /** Moves them to the Coordinator, one after the other. What is there leaves the browser at once, so nothing comes twice. */
    async function move(progress, workspace) {
        const list = left().reverse(); // the oldest first
        for (let n = 0; n < list.length; n++) {
            progress(n + 1, list.length);
            const { id, title, createdAt, messages } = list[n];
            await call('POST', '/upload', {
                title: title || 'New chat',
                created_at: new Date(createdAt || Date.now()).toISOString(),
                messages: messages.filter((m) => m.content).slice(-2000)
                    .map(({ role, content, model, reasoning }) => ({ role, content, model, reasoning })),
            }, workspace);
            browser.keep(browser.read().filter((c) => c.id !== id));
        }
        if (!left().length) browser.keep([]); // the empty ones
    }

    // -------------------------------------------------------------------------
    // Questions to the person
    // -------------------------------------------------------------------------
    /** A form in front of the page. A promise of what the person entered, or of null when they close it. */
    function form(text, button, input) {
        return new Promise((resolve) => {
            let entered = null;
            const dialog = h('dialog', { class: 'chat-dialog' }, h('form', {
                method: 'dialog',
                submit: () => { entered = input ? input.value.trim() : true; },
            },
            h('p', {}, text),
            input,
            h('div', { class: 'chat-dialog-buttons' },
                h('button', { type: 'button', class: 'plain', click: () => dialog.close() }, 'Cancel'),
                h('button', { type: 'submit', class: input ? 'main' : 'danger' }, button))));
            dialog.addEventListener('close', () => { dialog.remove(); resolve(entered || null); });
            document.body.append(dialog);
            dialog.showModal();
            if (input) input.select();
            else dialog.querySelector('.plain').focus(); // Enter by mistake deletes nothing
        });
    }

    // -------------------------------------------------------------------------
    // How long they are kept: the organisation decides (#622)
    // -------------------------------------------------------------------------
    const FREE = { keep_days: 0, delete_days: null, people_delete: 'yes', unrecorded: false };
    let rules = []; // of each workspace
    async function readRules() {
        const found = await call('GET', '/rules');
        rules = found.workspaces;
        document.getElementById('reading-link').hidden = !found.reads_others;
    }
    const ruleOf = (c) => rules.find((r) => r.workspace_id === c.workspace)?.[c.agents ? 'agents' : 'models'] || FREE;
    const days = (n) => (n === 1 ? 'one day' : `${n} days`);

    /** What the person is asked before one is deleted, or why it can't be. rule: ruleOf(c). */
    function beforeDeleting(rule) {
        if (rule.people_delete === 'list') return `You won't see it any more. Your organisation keeps it${rule.delete_days ? ` until ${days(rule.delete_days)} after its last message` : ''}.`;
        if (rule.keep_days) return `You can't bring it back. Your organisation keeps it until ${days(rule.keep_days)} after its last message.`;
        return "It can't be brought back.";
    }

    /** Whether the organisation keeps some that the person deletes. */
    const someAreKept = () => rules.some((r) => [r.models, r.agents].some((k) => k.keep_days || k.people_delete !== 'yes'));

    /** Whether the organisation allows chats without a record in a workspace. Without one: in any of theirs. */
    const mayBeUnrecorded = (workspace) => rules.some((r) => (!workspace || r.workspace_id === workspace) && (r.models.unrecorded || r.agents.unrecorded));

    function notKept(place) {
        place.replaceChildren(h('summary', {}, '🕶 Not kept'), h('p', {}, 'Nobody keeps what is said here, and it is gone when you close or reload this page. Your organisation still sees that you asked, when, and which model answered. A question to an expert is kept as always.'));
    }

    /** Writes into place how long a conversation is kept, in short, and more when somebody opens it. */
    function keptFor(place, rule) {
        const text = [
            { yes: 'You can delete it.', list: 'You can take it off your list. Your organisation still keeps it.', no: 'Your organisation doesn\'t let you delete it.' }[rule.people_delete],
            rule.people_delete === 'yes' && rule.keep_days > 0 && `What you delete is kept until ${days(rule.keep_days)} after the last message.`,
            'For a legal matter your organisation can keep conversations longer. Other people don\'t see yours here. For an audit or a legal matter it can let a named person read them, for a limited time, and each reading is recorded.',
        ].filter(Boolean).join(' ');
        place.replaceChildren(h('summary', {}, rule.delete_days ? `Deleted ${days(rule.delete_days)} after the last message` : 'Kept until it is deleted'), h('p', {}, text));
    }

    const sure = (text, button) => form(text, button);
    const newTitle = (title) => form('The name of this conversation', 'Save', h('input', { value: title, maxlength: 200, required: true, 'aria-label': 'Name' }));

    // -------------------------------------------------------------------------
    // The sidebar
    // -------------------------------------------------------------------------
    /**
     * list: the element for the conversations; search: the field above it.
     * conversations() gives those that were read, current() the ID of the one
     * on the screen. open(id, title), rename(c), remove(c), download(c),
     * move(c) (into a project) and more() do what they say; more is null when there are no others; found(text)
     * looks for some.
     */
    function sidebar({ list, search, conversations, current, open, rename, remove, download, move: moveIt, more, found, mayDelete = () => true, mayMove = () => false }) {
        let menuOf = null; // the ID of the conversation whose menu is open
        let results = null; // what was found, while something is looked for
        let asked = 0;

        // The whole line opens it; the button in it is there for the keyboard.
        const line = (c) => h('div', { class: 'conv-item' + (c.id === current() ? ' active' : ''), click: () => open(c) },
            h('button', { type: 'button', class: 'conv-open', title: c.title },
                h('span', {}, `${c.unrecorded ? '🕶 ' : c.web ? '🌐 ' : ''}${c.title || 'New chat'}`),
                c.excerpt && h('small', {}, c.excerpt)),
            !c.excerpt && h('button', {
                type: 'button', class: 'conv-more', title: 'Rename, download, delete and more', 'aria-label': `More about ${c.title}`, 'aria-expanded': String(menuOf === c.id), click: (e) => { e.stopPropagation(); menuOf = menuOf === c.id ? null : c.id; show(); },
            }, '⋯'),
            menuOf === c.id && !c.excerpt && h('div', { class: 'conv-menu' },
                ...[['Rename', rename], ['Download', download], mayMove(c) && ['Project…', moveIt], mayDelete(c) && ['Delete', remove]].filter(Boolean).map(([label, act]) => h('button', { type: 'button', click: (e) => { e.stopPropagation(); menuOf = null; show(); act(c); } }, label))));

        function show() {
            if (results) {
                list.replaceChildren(...(results.length ? results.map(line) : [h('p', { class: 'conv-hint' }, 'Nothing was found.')]));
                return;
            }
            const next = more();
            list.replaceChildren(...conversations().map(line), next ? h('button', { type: 'button', class: 'conv-next', click: next }, 'Show older ones') : '');
        }

        let waiting;
        search.addEventListener('input', () => {
            clearTimeout(waiting);
            waiting = setTimeout(async () => {
                const text = search.value.trim();
                const n = ++asked;
                let answer = null;
                if (text) {
                    try { answer = await found(text); } catch (e) {
                        if (n === asked) list.replaceChildren(h('p', { class: 'conv-hint' }, `The search doesn't work now: ${e.message}.`));
                        return;
                    }
                }
                if (n !== asked) return; // something else was typed meanwhile
                results = answer;
                show();
            }, 250);
        });
        return { show, endSearch: () => { if (results) { search.value = ''; results = null; asked++; } } };
    }

    root.Conversations = Object.freeze({ call, read, attachments, question, partsOf, browser, left, move, sure, readRules, ruleOf, someAreKept, beforeDeleting, keptFor, mayBeUnrecorded, notKept, newTitle, sidebar, CUT_OFF });
}(window));
