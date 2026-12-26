// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/reading.js
// PURPOSE:
//   The page /reading (templates/reading.html): other people's conversations,
//   for somebody whom an administrator allowed to read them (#622,
//   src/core/routes/conversation_access.py). It shows them as they were written,
//   as plain text and with every version, and can change nothing. The
//   Coordinator records each look.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, ConversationsAdmin */
'use strict';

/** One request to the Coordinator, which the app passes on (app/reading.py). */
async function ask(path) {
    let r;
    try {
        r = await fetch(`/ui/reading/conversation-access${path}`);
    } catch {
        return { ok: false, error: "This page can't be reached. Is this computer still connected?" };
    }
    if (r.status === 401) location.href = '/auth/login?next=/reading';
    return { ok: r.ok, status: r.status, data: await r.json().catch(() => null) };
}

const when = (at) => new Date(at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
const button = (text, click) => h('button', { type: 'button', class: 'btn btn-secondary', click }, text);
const place = document.getElementById('reading');

/** Puts something new on the page, and the keyboard with it. */
function show(...what) {
    place.replaceChildren(...what);
    const title = place.querySelector('h3');
    title.tabIndex = -1;
    title.focus();
}

const failed = (r, again) => show(h('section', { class: 'card' }, h('h3', {}, 'This can\'t be shown'), h('p', {}, ConversationsAdmin.failure(r)), button('Back', again)));

// -----------------------------------------------------------------------------
// One conversation
// -----------------------------------------------------------------------------
function messageCard(m, all) {
    const other = all.find((o) => o.number < m.number && o.parent === m.parent);
    const state = { stopped: 'Stopped by the person', failed: 'Broke off', writing: 'Still being written' }[m.state];
    return h('li', { class: `reading-message reading-${m.role}` },
        h('div', { class: 'reading-head' }, h('strong', {}, `${m.number}. ${m.role === 'user' ? 'Question' : `Answer${m.model ? ` of ${m.model}` : ''}`}`), h('span', {}, when(m.created_at)),
            m.uploaded && h('span', {}, 'Uploaded from a browser'), state && h('span', {}, state),
            other && h('span', {}, `Another version of ${other.number}`)),
        m.instructions && h('p', { class: 'reading-text' }, h('strong', {}, 'Instructions: '), m.instructions),
        h('p', { class: 'reading-text' }, m.content || (m.files?.length ? '' : '(No text)')),
        m.files?.length && h('p', {}, `Files: ${m.files.join(', ')}`),
        m.reasoning && h('details', {}, h('summary', {}, 'What the model thought'), h('p', { class: 'reading-text' }, m.reasoning)));
}

async function openConversation(access, c, back) {
    const path = `/${access.access_id}/conversations/${c.principal_id}/${c.conversation_id}`;
    const r = await ask(path);
    if (!r.ok) { failed(r, back); return; }
    let messages = r.data.messages;
    const list = h('ol', { class: 'reading-messages' });
    const earlier = h('div', {});
    function draw(more) {
        list.replaceChildren(...messages.map((m) => messageCard(m, messages)));
        earlier.replaceChildren(...(more ? [button('Show earlier messages', async (e) => {
            e.target.disabled = true;
            const next = await ask(`${path}?before=${messages[0].number}`);
            if (!next.ok) { failed(next, back); return; }
            messages = [...next.data.messages, ...messages];
            draw(next.data.earlier);
        })] : []));
    }
    draw(r.data.earlier);
    show(h('section', { class: 'card' }, button('← All conversations', back), h('h3', {}, c.title),
        h('p', { class: 'hint' }, `${c.person}, in ${c.workspace}. Begun ${when(c.created_at)}, last message ${when(c.changed_at)}.${c.taken_off ? ' The person took it off their list.' : ''}`),
        earlier, list));
}

// -----------------------------------------------------------------------------
// The conversations of one access
// -----------------------------------------------------------------------------
async function openAccess(access, back) {
    const again = () => openAccess(access, back);
    const list = h('ul', { class: 'reading-list' });
    const more = h('div', {});
    async function load(before) {
        const r = await ask(`/${access.access_id}/conversations${before ? `?before=${encodeURIComponent(before)}` : ''}`);
        if (!r.ok) { failed(r, start); return false; }
        list.append(...r.data.conversations.map((c) => h('li', {}, h('button', { type: 'button', class: 'reading-open', click: () => openConversation(access, c, again) },
            h('strong', {}, c.title), h('small', {}, `${c.person} · ${c.workspace} · ${when(c.changed_at)}${c.agents ? ' · with agents' : ''}${c.taken_off ? ' · taken off their list' : ''}`)))));
        more.replaceChildren(...(r.data.next ? [button('Show more', () => load(r.data.next))] : []));
        return true;
    }
    if (!await load()) return;
    show(h('section', { class: 'card' }, back && button('← What I may read', back), h('h3', {}, ConversationsAdmin.covers(access)),
        h('p', { class: 'hint' }, `Reason: ${access.reason}. You can read them until ${when(access.ends_at)}.`),
        access.may_download && h('p', {}, h('a', { class: 'link', href: `/ui/reading/conversation-access/${access.access_id}/download`, download: 'conversations.jsonl' }, '⬇ Download all, with their files')),
        list.children.length ? list : h('p', {}, 'There is no conversation.'), more));
}

async function start() {
    const r = await ask('/mine');
    if (!r.ok) { failed(r, start); return; }
    const all = r.data.access;
    if (all.length === 1) { await openAccess(all[0]); return; }
    show(h('section', { class: 'card' }, h('h3', {}, all.length ? 'What you may read' : 'There is nothing that you may read'),
        all.length ? h('ul', { class: 'reading-list' }, all.map((a) => h('li', {}, h('button', { type: 'button', class: 'reading-open', click: () => openAccess(a, start) },
            h('strong', {}, ConversationsAdmin.covers(a)), h('small', {}, `Reason: ${a.reason} · until ${when(a.ends_at)}`))))) : h('p', {}, 'An administrator can allow it, for a reason and a time.')));
}

start();
