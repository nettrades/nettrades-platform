// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/chat-list.js
// PURPOSE:
//   The conversations of the chat: the list in the sidebar, opening, naming,
//   downloading and deleting one, and moving those that only this browser has
//   to the Coordinator. It is a part of chat.js, which is loaded before it, and
//   uses its state and its elements. conversations.js says where they are kept.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, Conversations, Projects, state, writing, el, closeSidebar, settingsDropdown, save, saveText, renderMessages, renderAttachments, loadModels, loadReviews */
/* exported deleteAll, downloadAll, keepMarks, putIntoProject, showEarlier, showVersion */
'use strict';

// A conversation has the ID of the Coordinator once it is kept there.
const NEW = 'New chat';
const isKept = (c) => c.id.startsWith('cnv_');
const currentOne = () => state.conversations.find((c) => c.id === state.currentId);
const fromList = (c) => ({ id: c.conversation_id, title: c.title, workspace: c.workspace_id, agents: c.agents, project: c.project_id, web: c.web, messages: [], unread: true });
const say = (text) => { el.inputHint.textContent = text; };

async function loadConversations() {
    if (document.body.dataset.user) {
        try {
            const { conversations, next } = await Conversations.call('GET', '?limit=50');
            state.onCoordinator = true;
            state.conversations = conversations.map(fromList);
            state.next = next;
            await Conversations.readRules().catch(() => {}); // the Coordinator applies them either way
        } catch {
            say("The Coordinator can't keep conversations now. Until it can, you get answers only if your organisation allows chats without a record. This browser keeps them, on this computer only.");
        }
    }
    if (!state.onCoordinator) {
        state.conversations = Conversations.browser.read();
        for (const { messages } of state.conversations) {
            const last = messages.at(-1);
            if (last?.role === 'assistant' && !last.content && !last.note) last.note = 'No answer: this page was closed.';
        }
    }
    if (!state.conversations.length) newChat(false);
    else await switchChat(state.conversations[0].id);
    showTools(); // where conversations are kept decides what can be begun
    sidebar.show();
    offerToMove();
}

/** Under the list: how long the conversation on the screen is kept. */
function showKept() {
    const place = document.getElementById('kept-for');
    const { workspace = el.workspaceSelect.value, agents } = currentOne() || {};
    place.hidden = !state.onCoordinator;
    document.body.classList.toggle('unrecorded', Boolean(currentOne()?.unrecorded));
    document.getElementById('new-unrecorded').hidden = !state.onCoordinator || !Conversations.mayBeUnrecorded(el.workspaceSelect.value || workspace);
    if (!state.onCoordinator) return;
    if (currentOne()?.unrecorded) Conversations.notKept(place);
    else Conversations.keptFor(place, Conversations.ruleOf({ workspace, agents }));
}

async function moreConversations() {
    try {
        const { conversations, next } = await Conversations.call('GET', `?limit=50&before=${encodeURIComponent(state.next)}`);
        const known = new Set(state.conversations.map((c) => c.id));
        state.conversations.push(...conversations.filter((c) => !known.has(c.conversation_id)).map(fromList));
        state.next = next;
        sidebar.show();
    } catch (e) { say(`The older conversations can't be read: ${e.message}.`); }
}

/** The Coordinator has stored what was said already. */
function saveConversations() {
    if (state.onCoordinator) return;
    if (!Conversations.browser.keep(state.conversations)) say('This browser has no more room, so it does not keep this conversation. Export it if you need it.');
}

const sidebar = Conversations.sidebar({
    list: el.conversations,
    search: document.getElementById('conversation-search'),
    conversations: () => state.conversations,
    current: () => state.currentId,
    open(c) { switchChat(c.id); closeSidebar(); },
    mayDelete: (c) => !isKept(c) || Conversations.ruleOf(c).people_delete !== 'no',
    more: () => (state.next ? moreConversations : null),
    async found(text) {
        if (!state.onCoordinator) {
            const words = text.toLowerCase();
            return state.conversations.filter((c) => [c.title, ...c.messages.map((m) => m.content)].some((t) => t?.toLowerCase().includes(words)));
        }
        const { found } = await Conversations.call('GET', `/search?text=${encodeURIComponent(text)}`);
        return found.map((c) => {
            const known = state.conversations.find((k) => k.id === c.conversation_id) || fromList(c);
            if (!state.conversations.includes(known)) state.conversations.push(known);
            return { ...known, excerpt: c.excerpt };
        });
    },
    async rename(c) {
        const title = await Conversations.newTitle(c.title);
        if (!title) return;
        try {
            if (isKept(c)) await Conversations.call('PATCH', `/${c.id}`, { title });
        } catch (e) { say(`The name can't be changed: ${e.message}.`); return; }
        c.title = title;
        if (c.id === state.currentId) el.chatTitle.textContent = title;
        saveConversations();
        sidebar.show();
    },
    mayMove: (c) => isKept(c) && !c.web && Projects.isThere(),
    async move(c) {
        let project;
        try { project = await Projects.choose(c); } catch (e) { say(`The projects can't be read: ${e.message}.`); return; }
        if (project !== undefined) await putIntoProject(c, project);
    },
    async download(c) {
        if (isKept(c)) save(`/ui/conversations/conversations/${c.id}/download`, 'conversation.jsonl');
        else saveText(JSON.stringify(c), 'conversation.json', 'application/json');
    },
    async remove(c) {
        if (writing.has(c.id)) { say('An answer is being written. Stop it first.'); return; }
        if (!await Conversations.sure(`Delete “${c.title}”? ${isKept(c) ? Conversations.beforeDeleting(Conversations.ruleOf(c)) : "It can't be brought back."}`, 'Delete')) return;
        try {
            if (isKept(c)) await Conversations.call('DELETE', `/${c.id}`);
        } catch (e) { if (e.status !== 404) { say(`It wasn't deleted: ${e.message}.`); return; } }
        state.conversations = state.conversations.filter((k) => k !== c);
        saveConversations();
        if (c.id !== state.currentId) sidebar.show();
        else if (state.conversations.length) switchChat(state.conversations[0].id);
        else newChat();
    },
});

/** From its next question on, the chat uses this project; null takes it out of the one it is in. */
async function putIntoProject(c, project) {
    if (writing.has(c.id)) { say('An answer is being written. Stop it first.'); return; }
    try {
        if (isKept(c)) await Conversations.call('PUT', `/${c.id}/project`, { project });
    } catch (e) { say(`It stays where it is: ${e.message}.`); return; }
    c.project = project;
    if (c.id === state.currentId) { renderMessages(); el.messageInput.focus(); }
}

async function deleteAll() {
    settingsDropdown.classList.remove('open');
    if (writing.size) { say('An answer is being written. Stop it first.'); return; }
    const keeps = state.onCoordinator && Conversations.someAreKept();
    if (!await Conversations.sure(`Delete all your conversations? You can't bring them back.${keeps ? ' Your organisation keeps some of them longer.' : ''}`, 'Delete all')) return;
    try {
        if (state.onCoordinator) await Conversations.call('DELETE', '?all=true');
    } catch (e) { say(`They weren't deleted: ${e.message}.`); return; }
    state.conversations = [];
    state.next = null;
    saveConversations();
    if (state.onCoordinator) await loadConversations(); // those that people can't delete are still there
    if (!state.conversations.some(isKept)) newChat();
}

function downloadAll() {
    settingsDropdown.classList.remove('open');
    if (state.onCoordinator) save('/ui/conversations/conversations/download', 'conversations.jsonl');
    else saveText(JSON.stringify(state.conversations), 'conversations.json', 'application/json');
}

/** What this browser kept until now can go to the Coordinator. The person decides, and nothing is moved without them. */
function offerToMove() {
    const offer = document.getElementById('move-offer');
    const count = state.onCoordinator ? Conversations.left().length : 0;
    offer.hidden = !count;
    if (!count) return;
    const text = h('p', {}, `${count} earlier ${count === 1 ? 'conversation is' : 'conversations are'} only in this browser. With your account, you can go on with them on any computer.`);
    offer.replaceChildren(text, h('div', {},
        h('button', { type: 'button', async click(e) {
            e.target.parentElement.hidden = true;
            try {
                await Conversations.move((n, all) => { text.textContent = `Moving ${n} of ${all}…`; }, el.workspaceSelect.value);
                await loadConversations();
            } catch (err) {
                offerToMove();
                say(`The rest wasn't moved: ${err.message}.`);
            }
        } }, 'Move to my account'),
        h('button', { type: 'button', async click() {
            if (!await Conversations.sure("Delete the conversations that are only in this browser? They can't be brought back.", 'Delete')) return;
            Conversations.browser.keep([]);
            offerToMove();
        } }, 'Delete them')));
}

/** unrecorded: only this page has it, until it is closed (#622). */
function newChat(switchTo = true, unrecorded = false) {
    const conv = { id: `c${Date.now()}`, title: NEW, messages: [], createdAt: Date.now(), ...(unrecorded && { unrecorded, workspace: el.workspaceSelect.value }) };
    // One that nobody wrote in is enough.
    state.conversations = state.conversations.filter((c) => c.unread || c.messages.length);
    state.conversations.unshift(conv);
    state.currentId = conv.id;
    state.messages = conv.messages;
    state.attachments = [];
    saveConversations();
    sidebar.endSearch();
    sidebar.show();
    showKept();
    if (switchTo) {
        el.chatTitle.textContent = NEW;
        say(unrecorded ? 'Nobody keeps this chat. It is gone when you close or reload this page.' : '');
        renderMessages();
        renderAttachments();
        el.messageInput.focus();
    }
}

async function switchChat(id) {
    const conv = state.conversations.find((c) => c.id === id);
    if (!conv) return;
    state.currentId = id;
    state.messages = conv.messages;
    state.attachments = [];
    el.chatTitle.textContent = conv.title || NEW;
    sidebar.show();
    showKept();
    renderAttachments();
    // Its questions belong to the workspace it was begun in.
    if (conv.workspace && el.workspaceSelect.value && el.workspaceSelect.value !== conv.workspace) {
        el.workspaceSelect.value = conv.workspace;
        localStorage.setItem('nettrades-workspace', conv.workspace);
        loadModels();
    }
    renderMessages();
    if (conv.unread) await readAgain(conv);
    else loadReviews();
}

/** Reads a conversation from the Coordinator, and shows it if it is still the one on the screen. */
async function readAgain(conv) {
    let found;
    try { found = await Conversations.call('GET', `/${conv.id}`); } catch (e) {
        if (state.currentId === conv.id) say(e.status === 404 ? 'This conversation was deleted.' : `This conversation can't be read: ${e.message}.`);
        return;
    }
    if (writing.has(conv.id)) return; // the person went on meanwhile
    conv.unread = false;
    conv.earlier = found.earlier;
    conv.title = found.title;
    conv.agents = found.agents;
    conv.web = found.web;
    if (state.currentId === conv.id) showKept();
    conv.messages = found.messages.map(Conversations.read);
    sidebar.show();
    if (state.currentId !== conv.id) return;
    state.messages = conv.messages;
    el.chatTitle.textContent = conv.title;
    renderMessages();
    loadReviews();
    // On another computer, or in another window.
    if (conv.messages.some((m) => m.writing)) setTimeout(() => { if (state.currentId === conv.id && !document.hidden && !writing.has(conv.id)) readAgain(conv); }, 3000);
}

async function showEarlier(conv) {
    try {
        const { messages, earlier } = await Conversations.call('GET', `/${conv.id}?before=${conv.messages[0].number}`);
        conv.messages.unshift(...messages.map(Conversations.read));
        conv.earlier = earlier;
    } catch (e) { say(`The earlier messages can't be read: ${e.message}.`); return; }
    if (state.currentId !== conv.id) return;
    const { scrollHeight, scrollTop } = el.chatScroll;
    renderMessages();
    el.chatScroll.scrollTop = scrollTop + el.chatScroll.scrollHeight - scrollHeight;
}

/** Shows another question or answer that stands in the same place, with what followed it. */
async function showVersion(number) {
    const conv = currentOne();
    if (writing.has(conv.id)) return;
    try { await Conversations.call('PATCH', `/${conv.id}`, { show: number }); } catch (e) { say(`It can't be shown: ${e.message}.`); return; }
    await readAgain(conv);
}

/** What the person noted about a message: its question to an expert, whether it helped, and whether administrators may read it. */
function keepMarks(m) {
    const conv = state.conversations.find((c) => c.messages.includes(m));
    if (!conv || !isKept(conv) || !m.number) { saveConversations(); return; }
    Conversations.call('PUT', `/${conv.id}/messages/${m.number}/marks`, { review: m.review ?? null, rating: m.rating ?? null, reason: m.reason ?? null, example: m.example ?? null })
        .catch((e) => say(`This isn't noted in the conversation: ${e.message}.`));
}
