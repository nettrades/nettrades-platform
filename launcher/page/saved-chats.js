// =============================================================================
// FILE: launcher/page/saved-chats.js
// PURPOSE:
//   The chats that are saved on this computer (#9): the list beside the chat,
//   opening one, and deleting one, some or all. The NODE keeps them, encrypted,
//   in its own database (nettrades-node/internal/history); this page has no
//   copy. In an organisation its rule counts (#644): the NODE says for each
//   chat whether it can be deleted, and the page says it beforehand. chat-view.js, loaded after this file, says when to save.
//
//   A chat that the organisation answers isn't saved here: it belongs there
//   (organisation-chats.js), not to this computer.
//
//   talk is the chat that is open:
//     id, saved  how many of its messages the NODE has as they are now
//     unsaved    true when the person wants it to be kept nowhere
//     elsewhere  true for one that the organisation answers
//     instructions  what its model is told, { name, text } (presets.js)
//     gone       true when it was deleted; failed: when it couldn't be saved
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, ask, reason, askFirst, showToast, PolicyView */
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
        ...(m.files && { files: m.files.filter((f) => f.text || f.dataUrl).map(({ name, text, dataUrl }) => (dataUrl ? { name, picture: dataUrl } : { name, text })) }),
        ...(m.reasoning && { reasoning: m.reasoning }), ...(m.by && m.by.model && { model: m.by.model }),
        ...(m.sources && m.sources.sources.length && { sources: m.sources.sources, cited: m.sources.cited }),
        ...(m.note && { note: m.note }), ...(m.isError && { error: true }),
        ...(m.speed && { tokens: m.speed.tokens, per_second: m.speed.perSecond }),
    });

    const fromSaved = (s) => ({
        role: s.role, content: s.content, at: s.at, time: timeText(s.at),
        ...(s.role === 'assistant' && { reasoning: s.reasoning || '' }), ...(s.model && { by: { model: s.model } }),
        ...(s.sources && { sources: { cited: !!s.cited, sources: s.sources } }),
        ...(s.files && { files: s.files.map(({ name, text, picture }) => (picture ? { name, dataUrl: picture } : { name, text })) }),
        ...(s.note && { note: s.note }), ...(s.error && { isError: true }),
        ...(s.tokens && { speed: { tokens: s.tokens, perSecond: s.per_second || 0 } }),
    });

    /** The first words of a chat are its name, or else its first file. */
    function titleOf(messages) {
        const { content, files: [file] = [] } = messages.find((m) => m.role === 'user') || {};
        const words = (content || (file && file.name) || '').trim().replace(/\s+/g, ' ');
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

    const chats = (n) => (n === 1 ? 'one chat' : `${n} chats`);
    const Capital = (words) => words.charAt(0).toUpperCase() + words.slice(1);

    /** What deleting these does, to ask before it. del: "yes", "kept" or "no", as the NODE says it. */
    function deleting(found) {
        const count = (del) => found.filter((c) => (c.delete || 'yes') === del).length;
        const [gone, kept, no] = [count('yes'), count('kept'), count('no')];
        const all = found.length;
        return [
            gone && `${gone === all ? (all === 1 ? 'It is' : 'They are') : `${Capital(chats(gone))} ${gone === 1 ? 'is' : 'are'}`} deleted from this computer for good.`,
            kept && `${kept === all ? (all === 1 ? 'It leaves' : 'They leave') : `${Capital(chats(kept))} ${kept === 1 ? 'leaves' : 'leave'}`} your list. Your organisation keeps ${kept === 1 ? 'it' : 'them'} until its rule allows removing ${kept === 1 ? 'it' : 'them'}.`,
            no && `${no === all ? (all === 1 ? 'It stays' : 'They stay') : `${Capital(chats(no))} ${no === 1 ? 'stays' : 'stay'}`}: your organisation doesn't allow deleting ${no === 1 ? 'it' : 'them'}.`,
        ].filter(Boolean).join(' ');
    }

    /** What was done, afterwards. */
    function deletedText({ deleted = 0, kept = 0, refused = 0 }) {
        return [
            (deleted || !(kept || refused)) && `${Capital(chats(deleted))} ${deleted === 1 ? 'is' : 'are'} deleted for good.`,
            kept && `${Capital(chats(kept))} ${kept === 1 ? 'is' : 'are'} off your list; your organisation keeps ${kept === 1 ? 'it' : 'them'} for a time.`,
            refused && `${Capital(chats(refused))} ${refused === 1 ? 'stays' : 'stay'}: your organisation doesn't allow deleting ${refused === 1 ? 'it' : 'them'}.`,
        ].filter(Boolean).join(' ');
    }

    const api = { toSave, fromSaved, titleOf, dayOf, timeText, deleting, deletedText };
    root.SavedChats = api;
    if (typeof module !== 'undefined' && module.exports) { module.exports = api; return; }

    // ─── Saving ──────────────────────────────────────────────────────────────

    api.newTalk = () => ({ id: crypto.randomUUID(), saved: 0 });

    let list = [];        // what the NODE has, the last changed first
    let more = false;     // whether it has older ones
    let problem = '';     // why it can't say
    let rule = null;      // who decides how long they are kept (PolicyView.chatsView)
    let picked = null;    // the ids that are ticked, while some are being chosen
    let last = Promise.resolve(); // one request after the other, in their order
    const inTurn = (work) => { last = last.then(work, work); return last; };

    /** Saves what the NODE doesn't have yet. It never throws. */
    api.save = (talk, messages) => inTurn(async () => {
        if (talk.gone || talk.elsewhere || talk.unsaved) return;
        const ready = messages.filter((m) => !m.writing);
        const news = ready.slice(talk.saved);
        if (!news.length) return;
        const r = await ask('nodeConversationSave', talk.id, { from: talk.saved, title: talk.saved ? '' : titleOf(ready), messages: news.map(toSave), instructions: talk.instructions || { name: '', text: '' } });
        if (r.success) {
            talk.saved = ready.length;
            talk.failed = false;
            const c = r.data.conversation;
            list = [c, ...list.filter((x) => x.id !== c.id)];
            problem = '';
        } else if (r.status === 404) {
            talk.gone = true;
            list = list.filter((x) => x.id !== talk.id);
            if (chat && chat.talk() === talk) showToast('This chat was deleted from this computer meanwhile. What you see here isn\'t saved any more.', 'warning', 9000);
        } else if (!talk.failed) {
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
        const [r, policy] = await Promise.all([ask('nodeConversations', end ? { before: end.changed_at, id: end.id, limit: PAGE } : { limit: PAGE }), ask('nodePolicyGet')]);
        rule = PolicyView.chatsView(policy);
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
        chat.show(r.data.messages.map(fromSaved), { id: c.id, saved: r.data.messages.length, instructions: r.data.conversation.instructions || null });
        draw();
    }

    async function remove(c) {
        if (!await askFirst('Delete this chat?', `“${c.title}”: ${deleting([c])}`, 'Delete', 'btn-danger')) return;
        if (chat.talk().id === c.id) chat.fresh();
        const r = await inTurn(() => ask('nodeConversationDelete', c.id));
        if (!r.success && r.status !== 404) { showToast(`❌ Not deleted: ${reason(r)}`, 'error'); load(); return; }
        list = list.filter((x) => x.id !== c.id);
        // The rule may have changed since the question was asked.
        if (c.delete !== 'kept' && r.data && r.data.kept) showToast(deletedText({ kept: 1 }), 'info', 9000);
        draw();
        ui.search.focus();
    }

    async function removePicked() {
        const these = list.filter((c) => picked.has(c.id));
        if (!these.length) return;
        if (!await askFirst(`Delete ${chats(these.length)}?`, deleting(these), 'Delete', 'btn-danger')) return;
        if (picked.has(chat.talk().id)) chat.fresh();
        const done = { deleted: 0, kept: 0, refused: 0 };
        let wrong = '';
        await inTurn(async () => {
            for (const c of these) {
                const r = await ask('nodeConversationDelete', c.id);
                if (r.success || r.status === 404) done[r.data && r.data.kept ? 'kept' : 'deleted'] += 1;
                else if (r.status === 403) done.refused += 1;
                else { wrong = reason(r); break; }
            }
        });
        const count = done.deleted + done.kept + done.refused;
        if (wrong) showToast(`❌ ${chats(these.length - count)} not deleted: ${wrong}`, 'error', 9000);
        if (count) showToast(deletedText(done), done.refused ? 'warning' : 'success', 6000);
        picked = null;
        load();
        ui.search.focus();
    }

    async function removeAll() {
        const may = more ? (rule && rule.locked ? `${rule.rule} Chats from before that are deleted for good.` : 'Every chat that is saved on this computer is deleted for good.') : deleting(list);
        if (!await askFirst('Delete all chats?', may, 'Delete all', 'btn-danger')) return;
        chat.fresh();
        const r = await inTurn(() => ask('nodeConversationsDelete'));
        if (!r.success) showToast(`❌ Not deleted: ${reason(r)}`, 'error');
        else showToast(deletedText(r.data), r.data.refused ? 'warning' : 'success', 6000);
        load();
    }

    function row(c, openId) {
        return h('li', { class: c.id === openId ? 'open' : '' },
            picked && h('input', { type: 'checkbox', class: 'saved-pick', checked: picked.has(c.id), disabled: c.delete === 'no', 'aria-label': `Choose “${c.title}”`, change: (e) => { if (e.target.checked) picked.add(c.id); else picked.delete(c.id); foot(); } }),
            h('button', { type: 'button', class: 'saved-open', title: c.title, 'aria-current': c.id === openId ? 'true' : null, click: () => open(c) }, c.title),
            !picked && c.delete !== 'no' && h('button', { type: 'button', class: 'saved-delete', title: 'Delete', 'aria-label': `Delete “${c.title}”`, click: () => remove(c) }, '✕'));
    }

    /** What can be done with the list, below it. */
    function foot() {
        const plain = (words, click, props = {}) => h('button', { type: 'button', class: 'btn-plain', click, ...props }, words);
        const may = list.some((c) => c.delete !== 'no');
        fill(ui.foot,
            rule && rule.locked && h('p', { class: 'saved-note' }, `Set by your organisation: ${rule.rule}`),
            picked && plain(`Delete ${chats(picked.size)}…`, removePicked, { disabled: !picked.size }),
            picked && plain('Cancel', () => { picked = null; draw(); }),
            !picked && may && plain('Choose some…', () => { picked = new Set(); draw(); }),
            !picked && (may || problem) && plain('Delete all chats…', removeAll));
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
        const { unsaved } = chat.talk();
        ui.unsaved.hidden = !rule || !rule.unsaved;
        ui.notice.hidden = !unsaved;
        foot();
    }
    api.draw = draw;

    /** The list beside the chat. given.notice is shown while the open chat is one that isn't saved. */
    api.panel = (given) => {
        chat = given;
        picked = null;
        ui = {
            search: h('input', { type: 'search', placeholder: 'Find a chat', 'aria-label': 'Find a chat', input: draw }),
            list: h('div', { class: 'saved-list' }),
            foot: h('div', { class: 'saved-foot' }),
            unsaved: h('button', { type: 'button', class: 'btn-plain', hidden: true, click: () => { chat.show([], { ...api.newTalk(), unsaved: true }); draw(); } }, 'New chat without saving'),
            notice: given.notice,
        };
        load();
        return h('aside', { class: 'saved-chats', 'aria-label': 'Saved chats' }, ui.unsaved, ui.search, ui.list, ui.foot);
    };
})(typeof window !== 'undefined' ? window : globalThis);
