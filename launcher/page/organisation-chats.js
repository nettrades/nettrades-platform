// =============================================================================
// FILE: launcher/page/organisation-chats.js
// PURPOSE:
//   Chats with the models and agents of the organisation, on the chat screen
//   (#620): the part "Organisation" of the list beside the chat, the
//   workspace that they are asked in, and the answers. The main process asks
//   the Coordinator (organisation-chats.js); this page has no copy of a chat
//   but the one that is open.
//
//   WHERE A CHAT IS. One with a model on this computer is saved here
//   (saved-chats.js); one with the organisation is kept there, for somebody
//   who is signed in. When a person goes on with one at the other place, a
//   copy goes there: to the organisation only after a yes, because what was
//   said until then has never left this computer.
//
//   talk, the chat that is open, has besides what saved-chats.js says:
//     elsewhere     true for one that the organisation answers
//     conversation  its ID at the Coordinator, once it is kept there
//     workspace     the workspace that it belongs to
//   and each of its messages number, its number there. A question can have
//   files (chat-attachments.js); of one that was opened again only their names.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, ask, reason, askFirst, showToast, SavedChats, state */
(function (root) {
    'use strict';

    const { timeText, titleOf, dayOf } = root.SavedChats || require('./saved-chats');

    // ─── What the Coordinator has, as the chat shows it ──────────────────────

    /** The line under a stored message, or ''. */
    function noteOf(m) {
        if (m.role === 'user') return m.files && m.files.length ? `With: ${m.files.join(', ')}` : '';
        if (m.state === 'writing') return 'This answer is still being written.';
        if (m.state === 'stopped') return 'Stopped';
        if (m.state === 'failed') return m.content ? 'The answer stopped here.' : 'No answer.';
        if (m.finish_reason === 'length') return 'The answer is cut off here: this chat is as long as the model can follow. Start a new chat to go on.';
        const names = [...new Set((m.sources || []).map((s) => s && s.name).filter(Boolean))];
        return names.length ? `From: ${names.join(', ')}` : '';
    }

    const writtenBy = (model) => (model === 'Agents' ? { agents: true } : { model: model || '', where: 'organisation' });

    function fromStored(m) {
        const note = noteOf(m);
        return {
            role: m.role, content: m.content || '', number: m.number, at: m.created_at, time: timeText(m.created_at),
            ...(m.files && m.files.length && { files: m.files.map((name) => ({ name })) }),
            ...(m.role === 'assistant' && { reasoning: m.reasoning || '', by: writtenBy(m.model) }),
            ...(note && { note }),
        };
    }

    const days = (n) => (n === 1 ? 'one day' : `${n} days`);

    /** What deleting a chat does, to ask before it. rule: what the organisation says about such chats. */
    function deleting(rule) {
        if (rule.people_delete === 'list') return `It leaves your list. Your organisation keeps it${rule.delete_days ? ` until ${days(rule.delete_days)} after its last message` : ''}.`;
        if (rule.keep_days) return `You can't bring it back. Your organisation keeps it until ${days(rule.keep_days)} after its last message.`;
        return "It is deleted at your organisation, also for the browser, and can't be brought back.";
    }

    /** The messages that count: without errors, and without the answer that is being written. */
    const said = (messages) => messages.filter((m) => (m.content || m.files) && !m.isError && !m.writing);

    /** A message as it goes on on this computer: without its number, and without its files, which stay where they are. */
    const goingHome = ({ number, files, ...m }) => (files ? { ...m, content: m.content || m.note } : m);

    /** Puts what the main process says about a chat's place into it. sent: said() of the question. */
    function placed(talk, sent, msg, chat) {
        if (!chat) return;
        Object.assign(talk, { conversation: chat.id, workspace: chat.workspace });
        sent.slice(0, chat.brought || 0).forEach((m, i) => { m.number = i + 1; });
        if (!chat.question) return;
        sent[sent.length - 1].number = chat.question;
        msg.number = chat.answer;
        if (chat.kept === false) msg.note = "Your organisation couldn't store this answer. Copy it if you need it.";
    }

    const api = { fromStored, deleting, said, goingHome, placed };
    root.OrganisationChats = api;
    if (typeof module !== 'undefined' && module.exports) { module.exports = api; return; }

    // ─── Who is signed in, and where they ask ────────────────────────────────

    let offered = { signedIn: false, workspaces: [], workspace: '' }; // what coordinatorModels said last
    api.workspace = () => offered.workspace;

    /** The choice of a workspace, for somebody who has several. changed(): another one was chosen. */
    api.control = (changed) => {
        const select = h('select', { id: 'chat-workspace', change: () => { offered.workspace = select.value; changed(); } });
        const el = h('label', { hidden: true }, 'Workspace: ', select);
        const draw = () => {
            el.hidden = offered.workspaces.length < 2 || !state.selectedModel || state.selectedModel.startsWith('node:');
            select.replaceChildren(...offered.workspaces.map((w) => new Option(w.name, w.id)));
            select.value = offered.workspace;
        };
        return { el, draw };
    };

    // ─── The list ────────────────────────────────────────────────────────────

    let ui = null;
    let chat = null;      // what chat-view.js gives: { talk(), show(messages, talk), fresh() }
    let list = [];        // the last one first
    let next = '';        // where the older ones begin
    let rules = [];       // of each workspace
    let found = null;     // what the search gave, while something is looked for
    let problem = '';
    let there = false;    // whether this part of the list is shown
    let asked = 0;        // only the answer to the last request counts

    const ruleOf = (c) => (rules.find((r) => r.workspace_id === c.workspace) || {})[c.agents ? 'agents' : 'models'] || {};

    async function load(older = false) {
        const n = asked += 1;
        const r = await ask('organisationChats', older ? next : '');
        if (n !== asked) return;
        problem = r.success ? '' : reason(r);
        if (r.success) {
            list = older ? [...list, ...r.chats.filter((c) => !list.some((x) => x.id === c.id))] : r.chats;
            next = r.next;
            if (r.rules) rules = r.rules;
        }
        draw();
    }

    let waiting;
    function look() {
        clearTimeout(waiting);
        const text = ui.search.value.trim();
        if (!text) { found = null; load(); return; }
        waiting = setTimeout(async () => {
            const n = asked += 1;
            const r = await ask('organisationChatsSearch', text);
            if (n !== asked) return;
            problem = r.success ? '' : reason(r);
            found = r.success ? r.chats : [];
            draw();
        }, 250);
    }

    async function open(c) {
        const r = await ask('organisationChat', c.id);
        if (!r.success) {
            showToast(`❌ ${reason(r)}`, 'error');
            if (r.status === 404) load();
            return;
        }
        if (r.earlier) showToast('This chat is very long. You see its last part here, and all of it in the browser.', 'info', 9000);
        chat.show(r.messages.map(fromStored), { ...SavedChats.newTalk(), elsewhere: true, conversation: c.id, workspace: r.chat.workspace, agents: r.chat.agents });
        draw();
    }

    async function remove(c) {
        if (!await askFirst('Delete this chat?', `“${c.title}”: ${deleting(ruleOf(c))}`, 'Delete', 'btn-danger')) return;
        if (chat.talk().conversation === c.id) chat.fresh();
        const r = await ask('organisationChatDelete', c.id);
        if (!r.success && r.status !== 404) showToast(`❌ Not deleted: ${reason(r)}`, 'error');
        list = r.success ? list.filter((x) => x.id !== c.id) : list;
        if (found) found = found.filter((x) => x.id !== c.id);
        load();
        ui.search.focus();
    }

    const row = (c, openId) => h('li', { class: c.id === openId ? 'open' : '' },
        h('button', { type: 'button', class: 'saved-open', title: c.title, 'aria-current': c.id === openId ? 'true' : null, click: () => open(c) }, c.title, c.excerpt && h('small', {}, c.excerpt)),
        ruleOf(c).people_delete !== 'no' && h('button', { type: 'button', class: 'saved-delete', title: 'Delete', 'aria-label': `Delete “${c.title}”`, click: () => remove(c) }, '✕'));

    function draw() {
        if (!ui) return;
        ui.places.hidden = !offered.signedIn;
        if (!offered.signedIn) there = false;
        ui.here.hidden = there;
        ui.list.hidden = !there;
        for (const [b, on] of [[ui.toHere, !there], [ui.toThere, there]]) b.setAttribute('aria-pressed', String(on));
        const shown = found || list;
        const openId = chat.talk().conversation;
        const groups = new Map();
        for (const c of shown) { const day = dayOf(c.changed_at); groups.set(day, [...(groups.get(day) || []), c]); }
        fill(ui.chats,
            problem && h('p', { class: 'saved-note bad' }, `⚠️ ${problem}`),
            !problem && !shown.length && h('p', { class: 'saved-note' }, found ? 'No chat has these words.' : 'Your chats with your organisation are kept there. You find them here and in the browser.'),
            [...groups].map(([day, chats]) => [h('h3', {}, day), h('ul', {}, chats.map((c) => row(c, openId)))]),
            !found && next && h('button', { type: 'button', class: 'btn-plain', click: () => load(true) }, 'Show older chats'));
    }

    /** The list beside the chat with both of its parts. here: the one of this computer. */
    api.panel = (given, here) => {
        chat = given;
        const to = (words, where) => h('button', { type: 'button', click: () => { there = where; draw(); if (there) load(); } }, words);
        const search = h('input', { type: 'search', placeholder: 'Find in your chats', 'aria-label': 'Find in your chats with your organisation', input: look });
        const chats = h('div', { class: 'saved-list' });
        ui = { here, search, chats, toHere: to('This computer', false), toThere: to('Organisation', true), list: h('aside', { class: 'saved-chats', 'aria-label': 'Chats with your organisation' }, search, chats) };
        ui.places = h('div', { class: 'chat-places', role: 'group', 'aria-label': 'Which chats' }, ui.toHere, ui.toThere);
        found = null;
        const el = h('div', { class: 'chat-lists' }, ui.places, here, ui.list);
        draw();
        return el;
    };

    /** Another chat is open now: the list shows the part that it is in. */
    api.opened = (talk) => { if (offered.signedIn && (talk.elsewhere || talk.saved)) there = !!talk.elsewhere; draw(); };

    /** What coordinatorModels answered: whether somebody is signed in, and their workspaces. */
    api.offered = (r) => {
        const before = offered.signedIn;
        offered = { signedIn: !!r.signedIn, workspaces: r.workspaces || [], workspace: r.workspace || '' };
        if (offered.signedIn && !before) load();
        else draw();
    };

    // ─── Where a chat goes on ────────────────────────────────────────────────

    /**
     * Before a question: a chat goes on where its model is. become(messages,
     * talk) makes a copy the chat that is open. False: the person doesn't want
     * it to go to the organisation, and nothing was sent.
     */
    api.settle = async (messages, talk, isLocal, become) => {
        const before = said(messages);
        if (isLocal === !talk.elsewhere) return true;
        if (isLocal) {
            become(messages.map(goingHome), SavedChats.newTalk());
            if (before.length) showToast(`This chat goes on on this computer.${talk.conversation ? ' What was said before also stays with your organisation.' : ''}`, 'info', 6000);
            return true;
        }
        if (before.length) {
            const kept = offered.signedIn && !talk.unsaved ? ' It is kept there with your other chats, and you can go on with it in a browser.' : '';
            const yes = await askFirst('Go on with this chat at your organisation?', `It is kept only on this computer so far. All of it goes to your organisation's Coordinator now, because the model there needs it to answer.${kept}`, 'Send it there');
            if (!yes) return false;
        }
        become([...messages], { ...SavedChats.newTalk(), elsewhere: true, ...(talk.unsaved && { unsaved: true }) });
        return true;
    };

    // ─── Files ───────────────────────────────────────────────────────────────

    /** Whether files can go with a question to what is chosen. The agents take them from somebody who is signed in. */
    api.takesFiles = () => state.selectedModel.startsWith('org:') || (state.selectedModel === 'coordinator' && offered.signedIn);

    /** The files of a question, to send it again in other words. Null when they can't be read now, and the person is told. */
    api.filesOf = async (msg, talk) => {
        if (!msg.files || msg.files.every((f) => f.dataUrl || f.text)) return msg.files || [];
        const r = await ask('organisationChatFiles', talk.conversation, msg.number);
        if (!r.success) showToast(`❌ The files of this message can't be read now: ${reason(r)}`, 'error');
        return r.success ? r.files : null;
    };

    // ─── An answer ───────────────────────────────────────────────────────────

    /**
     * The organisation's answer to the last question of messages, into msg.
     * view: what chat-view.js gives: asWritten(msg, ask), finish(msg, r, who),
     * toSend(messages) and draw().
     */
    api.answer = async (msg, messages, talk, view) => {
        msg.waiting = 'Waiting for the Coordinator…';
        const agents = state.selectedModel === 'coordinator';
        if (agents && !offered.signedIn) { await fromTheAgents(msg, messages, view); return; }
        const kept = offered.signedIn && !talk.unsaved;
        const sent = said(messages);
        const body = { ...(agents ? { agents } : { model: state.selectedModel.slice('org:'.length) }), messages: sent.map(({ role, content, files, number }) => ({ role, content, number, ...(files && !number && { files }) })) };
        if (state.temperature !== null && !agents) body.temperature = state.temperature;
        if (offered.signedIn) body.chat = kept ? { id: talk.conversation || '', workspace: talk.workspace || offered.workspace, title: titleOf(sent) || 'Files', begun: sent[0].at } : null;
        const r = await view.asWritten(msg, (id) => window.api.coordinatorChatStream(id, body));
        if (r.by) msg.by = r.by;
        view.finish(msg, r, 'The Coordinator');
        placed(talk, sent, msg, r.chat);
        if (kept) { there = true; load(); }
    };

    /**
     * The Coordinator's agents, for a Launcher that asks with the
     * Coordinator's own key. The conversation keeps one thread, so the
     * Coordinator can keep it on the same machines from one question to the
     * next.
     */
    async function fromTheAgents(msg, messages, view) {
        view.draw({ toEnd: true });
        if (!state.threadId) state.threadId = crypto.randomUUID();
        const r = await window.api.chatInvoke({ messages: view.toSend(messages), threadId: state.threadId });
        msg.writing = false;
        msg.waiting = '';
        if (r.success) {
            msg.content = r.reply || '';
            if (!msg.content) msg.note = 'The Coordinator gave no answer.';
            msg.by = { track: r.active_track || 'unknown', intent: r.intent || 'general' };
            state.activeTrack = msg.by.track;
            tellOfFailover();
            return;
        }
        msg.isError = true;
        if (r.status === 503) {
            // The computers this conversation runs on can't be reached now,
            // and no other may be used for it.
            const seconds = r.retryAfter || 30;
            msg.content = `⏳ The computers this chat runs on are recovering. Try again in ${seconds} seconds: nothing is lost.`;
            return;
        }
        msg.content = `❌ The Coordinator did not answer: ${r.error || 'the request failed'}`;
    }

    let lastFailover = null; // told once

    /** Says so when the Coordinator had to use other machines than usual. */
    async function tellOfFailover() {
        let r;
        try { r = await window.api.getRoutingEvents(1); } catch (_) { return; }
        const ev = r && r.success && Array.isArray(r.events) ? r.events[r.events.length - 1] : null;
        if (!ev || !String(ev.event).startsWith('failover_tier') || ev.ts === lastFailover) return;
        lastFailover = ev.ts;
        const text = {
            failover_tier2: '⚠️ RPC cluster unreachable — routing to data-centre tier.',
            failover_tier3: '⚠️ Partial RPC rebuild — running on fewer workers.',
            failover_tier4: '⚠️ Falling back to GPU marketplace.',
            failover_tier5: '⚠️ Falling back to external API. Prompt leaves the network.',
            failover_tier6: '❌ Cluster recovering — no fallback permitted. Please retry.',
        }[ev.event] || `⚠️ Failover event: ${ev.event}`;
        showToast(text, ev.event === 'failover_tier6' ? 'error' : 'warning', 8000);
    }
})(typeof window !== 'undefined' ? window : globalThis);
