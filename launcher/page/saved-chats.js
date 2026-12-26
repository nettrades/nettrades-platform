// =============================================================================
// FILE: launcher/page/saved-chats.js
// PURPOSE:
//   The chats that are saved on this computer (#9): the list beside the chat,
//   opening one, and deleting one or all. The NODE keeps them, encrypted, in
//   its own database (nettrades-node/internal/history); this page has no
//   copy. chat-view.js, loaded after this file, says when to save.
//
//   A chat in which the Coordinator's agent answered isn't saved here: it
//   belongs to the organisation, not to this computer.
//
//   talk is the chat that is open:
//     id, saved  how many of its messages the NODE has as they are now
//     elsewhere  true once the Coordinator's agent was asked in it
//     gone       true when it was deleted; failed: when it couldn't be saved
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, ask, reason, askFirst, showToast */
(function (root) {
    'use strict';

    const PAGE = 100;

    // ─── A message here, and as the NODE keeps it ────────────────────────────

    /** A time as the chat shows it: the hour, and the day unless it is today. */
    function timeText(at, now = new Date()) {
        const t = new Date(at);
        const hour = t.toLocaleTimeString();
        return t.toDateString() === now.toDateString() ? hour : `${t.toLocaleDateString()}, ${hour}`;
    }

    const toSave = (m) => ({
        role: m.role, content: m.content, at: m.at,
        ...(m.reasoning && { reasoning: m.reasoning }), ...(m.by && m.by.model && { model: m.by.model }),
        ...(m.note && { note: m.note }), ...(m.isError && { error: true }),
        ...(m.speed && { tokens: m.speed.tokens, per_second: m.speed.perSecond }),
    });

    const fromSaved = (s) => ({
        role: s.role, content: s.content, at: s.at, time: timeText(s.at),
        ...(s.role === 'assistant' && { reasoning: s.reasoning || '' }), ...(s.model && { by: { model: s.model } }),
        ...(s.note && { note: s.note }), ...(s.error && { isError: true }),
        ...(s.tokens && { speed: { tokens: s.tokens, perSecond: s.per_second || 0 } }),
    });

    /** The first words of a chat are its name. */
    function titleOf(messages) {
        const words = ((messages.find((m) => m.role === 'user') || {}).content || '').trim().replace(/\s+/g, ' ');
        const letters = [...words];
        return letters.length <= 60 ? words : `${letters.slice(0, 60).join('').replace(/\s\S*$/, '')}…`;
    }

    /** The heading a chat is listed under. */
    function dayOf(at, now = new Date()) {
        const start = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
        const days = Math.round((start(now) - start(new Date(at))) / 86400000);
        if (days <= 0) return 'Today';
        if (days === 1) return 'Yesterday';
        return days <= 7 ? 'The last 7 days' : days <= 30 ? 'The last 30 days' : 'Older';
    }

    const api = { toSave, fromSaved, titleOf, dayOf, timeText };
    root.SavedChats = api;
    if (typeof module !== 'undefined' && module.exports) { module.exports = api; return; }

    // ─── Saving ──────────────────────────────────────────────────────────────

    api.newTalk = () => ({ id: crypto.randomUUID(), saved: 0 });

    let list = [];        // what the NODE has, the last changed first
    let more = false;     // whether it has older ones
    let problem = '';     // why it can't say
    let last = Promise.resolve(); // one request after the other, in their order
    const inTurn = (work) => { last = last.then(work, work); return last; };

    /** Saves what the NODE doesn't have yet. It never throws. */
    api.save = (talk, messages) => inTurn(async () => {
        if (talk.gone || talk.elsewhere) return;
        const ready = messages.filter((m) => !m.writing);
        const news = ready.slice(talk.saved);
        if (!news.length) return;
        const r = await ask('nodeConversationSave', talk.id, { from: talk.saved, title: talk.saved ? '' : titleOf(ready), messages: news.map(toSave) });
        if (r.success) {
            talk.saved = ready.length;
            talk.failed = false;
            const c = r.data.conversation;
            list = [c, ...list.filter((x) => x.id !== c.id)];
            problem = '';
        } else if (r.status === 404) talk.gone = true; // deleted meanwhile
        else if (!talk.failed) {
            talk.failed = true; // told once for each chat
            showToast(`⚠️ This chat isn't saved: ${reason(r)}`, 'warning', 9000);
        }
        draw();
    });

    // ─── The list ────────────────────────────────────────────────────────────

    let ui = null; // the list on the screen
    let chat = null; // what chat-view.js gives: { talk(), show(messages, talk), fresh() }

    async function load(older = false) {
        const end = older && list[list.length - 1];
        const r = await ask('nodeConversations', end ? { before: end.changed_at, id: end.id, limit: PAGE } : { limit: PAGE });
        problem = r.success ? '' : reason(r);
        if (r.success) {
            const page = r.data.conversations;
            list = end ? [...list, ...page.filter((c) => !list.some((x) => x.id === c.id))] : page;
            more = page.length === PAGE;
        }
        draw();
    }

    async function open(c) {
        const r = await ask('nodeConversation', c.id);
        if (!r.success) {
            showToast(`❌ ${reason(r)}`, 'error');
            if (r.status === 404) load();
            return;
        }
        chat.show(r.data.messages.map(fromSaved), { id: c.id, saved: r.data.messages.length });
        draw();
    }

    async function remove(c) {
        if (!await askFirst('Delete this chat?', `“${c.title}” is deleted from this computer for good.`, 'Delete', 'btn-danger')) return;
        const mine = chat.talk().id === c.id;
        if (mine) chat.fresh();
        const r = await inTurn(() => ask('nodeConversationDelete', c.id));
        if (!r.success && r.status !== 404) { showToast(`❌ Not deleted: ${reason(r)}`, 'error'); load(); return; }
        list = list.filter((x) => x.id !== c.id);
        draw();
        ui.search.focus();
    }

    async function removeAll() {
        if (!await askFirst('Delete all chats?', 'Every chat that is saved on this computer is deleted for good.', 'Delete all', 'btn-danger')) return;
        chat.fresh();
        const r = await inTurn(() => ask('nodeConversationsDelete'));
        if (!r.success) showToast(`❌ Not deleted: ${reason(r)}`, 'error');
        else showToast(r.data.deleted === 1 ? 'One chat is deleted' : `${r.data.deleted} chats are deleted`, 'success');
        load();
    }

    function row(c, openId) {
        return h('li', { class: c.id === openId ? 'open' : '' },
            h('button', { type: 'button', class: 'saved-open', title: c.title, 'aria-current': c.id === openId ? 'true' : null, click: () => open(c) }, c.title),
            h('button', { type: 'button', class: 'saved-delete', title: 'Delete', 'aria-label': `Delete “${c.title}”`, click: () => remove(c) }, '✕'));
    }

    function draw() {
        if (!ui) return;
        const words = ui.search.value.trim().toLowerCase();
        const found = list.filter((c) => c.title.toLowerCase().includes(words));
        const days = new Map();
        for (const c of found) days.set(dayOf(c.changed_at), [...(days.get(dayOf(c.changed_at)) || []), c]);
        const openId = chat.talk().id;
        fill(ui.list,
            problem && h('p', { class: 'saved-note bad' }, `⚠️ ${problem}`),
            !problem && !found.length && h('p', { class: 'saved-note' }, words ? 'No chat has this in its name.' : 'Your chats are saved here, on this computer only.'),
            [...days].map(([day, chats]) => [h('h3', {}, day), h('ul', {}, chats.map((c) => row(c, openId)))]),
            more && h('button', { type: 'button', class: 'btn-plain', click: () => load(true) }, 'Show older chats'));
        ui.all.hidden = !list.length && !problem;
    }
    api.draw = draw;

    /** The list beside the chat. */
    api.panel = (given) => {
        chat = given;
        ui = {
            search: h('input', { type: 'search', placeholder: 'Find a chat', 'aria-label': 'Find a chat', input: draw }),
            list: h('div', { class: 'saved-list' }),
            all: h('button', { type: 'button', class: 'btn-plain', click: removeAll }, 'Delete all chats…'),
        };
        load();
        return h('aside', { class: 'saved-chats', 'aria-label': 'Saved chats' }, ui.search, ui.list, h('div', { class: 'saved-foot' }, ui.all));
    };
})(typeof window !== 'undefined' ? window : globalThis);
