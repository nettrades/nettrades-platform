// =============================================================================
// FILE: launcher/page/presets.js
// PURPOSE:
//   "Instructions" above the chat (#296): what a model on this computer is told
//   before it answers, such as "Answer in short sentences". A person writes
//   them once, gives them a name, and chooses them in any chat.
//
//   The NODE keeps them, encrypted (nettrades-node/internal/preset). A chat
//   has its own copy, { name, text } in talk.instructions, which is saved with
//   it (saved-chats.js). So a chat goes on as it began when the saved ones are
//   changed or deleted later; the menu then says "only in this chat".
//
//   They are for a model on this computer, and aren't sent to the Coordinator:
//   with one of the organisation's models the menu isn't there.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, ask, askFirst, reason, showToast, openDialog, closeDialog */
(function (root) {
    'use strict';

    // As the NODE has them (internal/preset).
    const MOST_NAME = 80;
    const MOST_TEXT = 20000;

    // The values of the menu that aren't the id of saved instructions.
    const NONE = '';
    const OWN = 'own'; // what this chat has isn't among the saved ones
    const NEW = 'new';

    const same = (a, b) => a.name === b.name && a.text === b.text;

    /** The menu for a chat: { value, options: [[value, text], …] }. has: its instructions, or nothing. */
    function menuOf(saved, has) {
        const mine = has && saved.find((p) => same(p, has));
        return {
            value: mine ? mine.id : has ? OWN : NONE,
            options: [
                [NONE, 'None'],
                ...(has && !mine ? [[OWN, `${has.name} (only in this chat)`]] : []),
                ...saved.map((p) => [p.id, p.name]),
                [NEW, 'New…'],
            ],
        };
    }

    /** What a model is sent: the instructions first, then what was said. */
    const withInstructions = (messages, has) => (has ? [{ role: 'system', content: has.text }, ...messages] : messages);

    const api = { menuOf, withInstructions };
    root.Presets = api;
    if (typeof module !== 'undefined' && module.exports) { module.exports = api; return; }

    /**
     * The menu. talk() is the chat that is open, can() whether a model on this
     * computer is chosen.
     */
    api.control = (talk, can) => {
        let saved = []; // as the NODE has them, by name
        const select = h('select', { id: 'chat-instructions', change: choose });
        const edit = h('button', { type: 'button', class: 'btn-plain', id: 'chat-instructions-edit', 'aria-label': 'Edit the instructions', click: () => write(talk().instructions) }, 'Edit');
        const el = h('span', { class: 'chat-instructions' }, h('label', { title: 'What the model is told before it answers, in this chat. For example: “Answer in short sentences”, or “You help me with letters to customers”.' }, 'Instructions ', select), edit);

        function draw() {
            const { instructions } = talk() || {};
            const menu = menuOf(saved, instructions);
            el.hidden = !can();
            fill(select, menu.options.map(([value, text]) => h('option', { value }, text)));
            select.value = menu.value;
            edit.hidden = !instructions;
        }

        async function load() {
            const r = await ask('nodePresets');
            // Why it failed is said when somebody saves some: a chat works without them.
            if (r.success) saved = r.data.presets;
            draw();
        }

        function choose() {
            const { value } = select;
            if (value === NEW) { write(null); draw(); return; } // the menu stays as it was until they are saved
            const p = saved.find((x) => x.id === value);
            if (p) talk().instructions = { name: p.name, text: p.text };
            else if (value === NONE) talk().instructions = null;
            draw();
        }

        /** The dialog for new instructions, or for what this chat has. */
        function write(has) {
            const chat = talk(); // it stays this one, whatever is opened meanwhile
            const old = has && saved.find((p) => same(p, has));
            const id = old ? old.id : crypto.randomUUID(); // once, so saving again after a lost answer makes no second one
            const name = h('input', { type: 'text', id: 'instructions-name', maxlength: MOST_NAME, required: true, autofocus: '', placeholder: 'Short answers', value: has ? has.name : '' });
            const text = h('textarea', { id: 'instructions-text', rows: 8, maxlength: MOST_TEXT, required: true, spellcheck: 'true', placeholder: 'Answer in short sentences, and say when you aren\'t sure.' });
            text.value = has ? has.text : '';
            const wrong = h('p', { class: 'saved-note bad', role: 'alert', hidden: true });
            const save = h('button', { type: 'submit', class: 'btn btn-primary' }, 'Save');

            async function submit(e) {
                e.preventDefault();
                save.disabled = true;
                const r = await ask('nodePresetSave', id, { name: name.value, text: text.value });
                save.disabled = false;
                if (!r.success) { wrong.textContent = `Not saved: ${reason(r)}`; wrong.hidden = false; return; }
                const { preset } = r.data;
                chat.instructions = { name: preset.name, text: preset.text };
                closeDialog();
                await load();
            }

            async function remove() {
                if (!await askFirst(`Delete “${old.name}”?`, 'These instructions are deleted from this computer. Chats that have them already keep them.', 'Delete', 'btn-danger')) return;
                const r = await ask('nodePresetDelete', id);
                if (!r.success && r.status !== 404) showToast(`❌ Not deleted: ${reason(r)}`, 'error');
                await load();
            }

            openDialog([h('h2', {}, has ? 'Edit the instructions' : 'New instructions'),
                h('p', {}, 'What the model is told before it answers. They are saved on this computer, and you can choose them in any chat.'),
                h('form', { class: 'instructions-form', submit },
                    h('label', { for: 'instructions-name' }, 'Name'), name,
                    h('label', { for: 'instructions-text' }, 'Instructions'), text,
                    wrong,
                    h('div', { class: 'buttons' }, save,
                        h('button', { type: 'button', class: 'btn', click: closeDialog }, 'Cancel'),
                        old && h('button', { type: 'button', class: 'btn btn-danger', click: remove }, 'Delete…')))],
            { label: 'Instructions' });
        }

        draw();
        load();
        return { el, draw };
    };
})(typeof window !== 'undefined' ? window : globalThis);
