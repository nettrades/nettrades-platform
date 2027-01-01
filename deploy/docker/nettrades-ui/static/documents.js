// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/documents.js
// PURPOSE:
//   The page /documents (templates/documents.html): the documents that the
//   chat can answer from (documents-list.js). Every member of the workspace
//   sees them, adds some and can open them; who added one, or manages the
//   workspace, deletes it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, DocumentsList */
'use strict';

const page = document.getElementById('page');

async function start() {
    const me = await DocumentsList.call('GET', 'identity/me');
    const all = Object.entries(me.workspace_names || {});
    const choice = h('select', { 'aria-label': 'Workspace', change: () => {
        localStorage.setItem('nettrades-workspace', choice.value);
        list.clear();
        list.show();
    } }, all.map(([id, name]) => h('option', { value: id }, name)));
    choice.value = localStorage.getItem('nettrades-workspace') || me.default_workspace_id;
    if (choice.selectedIndex < 0) choice.selectedIndex = 0;
    const list = DocumentsList({
        workspace: () => choice.value,
        about: 'In the chat, turn on "📚 Documents" to get answers from them, with the passages they come from. Every member of the workspace can open them. They stay on your organisation\'s computers.',
        none: 'There are no documents in this workspace yet.',
    });
    page.append(h('div', { class: 'card' },
        h('div', { class: 'card-head' }, h('h3', {}, 'Documents of this workspace'), all.length > 1 && choice),
        list.element));
    await list.show();
}

start().catch((e) => { page.append(h('p', { class: 'hint', role: 'status' }, `The documents can't be shown: ${e.message}.`)); });
