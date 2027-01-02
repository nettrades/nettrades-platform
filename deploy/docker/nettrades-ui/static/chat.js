// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/chat.js
// PURPOSE:
//   The chat (templates/index.html): the messages, files and speech, and the
//   answers, which arrive as they are written. The conversations are kept on
//   the Coordinator (conversations.js), or in this browser for somebody who
//   isn't signed in.
//
//   The administrator decides which models a person can choose from and which
//   one answers when they choose none. Each answer says which model wrote it.
//
//   A message is { role, content }, and can have:
//     attachments  the files that go with it: { name, dataUrl } for a picture,
//                  { name, text } for another one. This browser keeps their
//                  names only
//     number, parent  its number on the Coordinator, and that of the message
//                  before it
//     versions     the numbers of all that was asked or answered in its place
//     reasoning    what a reasoning model thought before it answered
//     model, tokens, seconds  who wrote an answer, its size and its time
//     note         a line under it: stopped, cut off, failed
//     login        true when the person has to log in to go on
//     searched     the words that were sent to a search of the web (web-chat.js)
//     sources      the passages of documents, or the pages of the web, it was
//                  given (sources.js), and
//     workspace    the workspace they are in. This browser keeps where they
//                  are from, not what they say
//     assistant    the one that was asked: { id, version, name } (assistants.js)
//     review       the ID of a question to an expert about it (#238)
//     request      the Coordinator's ID of an answer, to say whether it helped
//     rating, reason  what the person said about it
//
//   What a model wrote is shown by Markdown.show (markdown.js, the same as in
//   the Launcher), and all else is set as text (dom.js). Nothing is ever read
//   as HTML.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, Assistants, Conversations, Experts, Markdown, Memory, Projects, RatingExamples, SessionRating, Sources, WebChat */
'use strict';

const state = {
    onCoordinator: false, // where the conversations are kept
    next: null,       // where the list goes on, on the Coordinator
    conversations: [],
    currentId: null,
    messages: [],     // of the current conversation: its own list, not a copy
    attachments: [],  // the files that go with the next message
};
const writing = new Map();    // ID of a conversation -> what stops the answer in it
const drawn = new WeakMap();  // message -> its element on the page
const reviews = new Map();    // ID of a question to an expert -> what has become of it
const before = new WeakMap(); // message -> what experts answered to a similar one before

const el = {
    sidebar: document.getElementById('sidebar'),
    sidebarOverlay: document.getElementById('sidebar-overlay'),
    conversations: document.getElementById('conversations'),
    chatScroll: document.getElementById('chat-scroll'),
    emptyState: document.getElementById('empty-state'),
    chatTitle: document.getElementById('chat-title'),
    modelSelect: document.getElementById('model-select'),
    workspaceSelect: document.getElementById('workspace-select'),
    messageInput: document.getElementById('message-input'),
    sendBtn: document.getElementById('send-btn'),
    documentsBtn: document.getElementById('documents-btn'),
    attachBtn: document.getElementById('attach-btn'),
    fileInput: document.getElementById('file-input'),
    voiceBtn: document.getElementById('voice-btn'),
    attachmentsPreview: document.getElementById('attachments-preview'),
    inputHint: document.getElementById('input-hint'),
    statusText: document.getElementById('status-text'),
};

// -----------------------------------------------------------------------------
// Who is signed in. The app writes it on <body>.
// -----------------------------------------------------------------------------
function showUser() {
    const { user, admin } = document.body.dataset;
    const slot = document.getElementById('auth-slot');
    if (!user) {
        slot.replaceChildren(h('a', { href: '/auth/login?next=/chat', class: 'login-link' }, 'Sign in'));
        return;
    }
    const menu = h('div', { class: 'user-menu-dropdown' },
        admin && h('a', { href: '/admin' }, 'Admin console'),
        h('a', { href: '/auth/logout' }, 'Sign out'));
    slot.replaceChildren(h('div', { class: 'user-menu' },
        h('button', { class: 'user-menu-button', click: () => menu.classList.toggle('open') },
            h('span', { class: 'user-avatar' }, [...user][0].toUpperCase()),
            h('span', { class: 'user-name' }, user),
            h('span', {}, '▾')),
        menu));
    document.addEventListener('click', (e) => { if (!e.target.closest('.user-menu')) menu.classList.remove('open'); });
}

// -----------------------------------------------------------------------------
// Sidebar (mobile)
// -----------------------------------------------------------------------------
document.getElementById('mobile-menu').addEventListener('click', () => {
    el.sidebar.classList.add('open');
    el.sidebarOverlay.classList.add('open');
});
document.getElementById('sidebar-close').addEventListener('click', closeSidebar);
el.sidebarOverlay.addEventListener('click', closeSidebar);
function closeSidebar() {
    el.sidebar.classList.remove('open');
    el.sidebarOverlay.classList.remove('open');
}

// -----------------------------------------------------------------------------
// Settings & Export
// -----------------------------------------------------------------------------
const settingsToggle = document.getElementById('settings-toggle');
const settingsDropdown = document.getElementById('settings-dropdown');
const systemPromptInput = document.getElementById('system-prompt');

// Load saved system prompt
systemPromptInput.value = localStorage.getItem('nettrades-system-prompt') || '';

settingsToggle.addEventListener('click', (e) => {
    e.stopPropagation();
    settingsDropdown.classList.toggle('open');
});
document.addEventListener('click', (e) => {
    if (!e.target.closest('.settings-menu')) {
        settingsDropdown.classList.remove('open');
    }
});
systemPromptInput.addEventListener('input', () => {
    localStorage.setItem('nettrades-system-prompt', systemPromptInput.value);
});

function exportChat() {
    if (!state.messages.length) return;
    let md = `# NETTRADES Chat Export\n\nDate: ${new Date().toLocaleString()}\n\n`;
    state.messages.forEach(m => {
        md += `### ${m.role === 'user' ? 'User' : 'Assistant'}\n\n${m.content}\n\n`;
    });

    saveText(md, `nettrades-chat-${Date.now()}.md`, 'text/markdown');
    settingsDropdown.classList.remove('open');
}

/** A file for the person, from an address of this site. */
const save = (href, name) => h('a', { href, download: name }).click();
function saveText(text, name, type) {
    const url = URL.createObjectURL(new Blob([text], { type }));
    save(url, name);
    URL.revokeObjectURL(url);
}

// -----------------------------------------------------------------------------
// Messages
// -----------------------------------------------------------------------------
function renderMessages() {
    showTools();
    SessionRating.show(state.currentId);
    Assistants.show(assistantOf(currentOne()), {
        leave() { currentOne().assistant = null; saveConversations(); renderMessages(); el.messageInput.focus(); },
        ask: usePrompt,
    });
    Projects.show(currentOne(), { agents: el.modelSelect.value === 'agents', leave: () => putIntoProject(currentOne(), null) });
    const busy = writing.has(state.currentId);
    el.sendBtn.classList.toggle('stop', busy);
    el.sendBtn.textContent = busy ? '■' : '➤';
    el.sendBtn.title = busy ? 'Stop' : 'Send';
    if (!state.messages.length) {
        el.chatScroll.replaceChildren(el.emptyState);
        return;
    }
    const conv = currentOne();
    el.chatScroll.replaceChildren(
        conv.earlier ? h('button', { type: 'button', class: 'earlier', click: () => showEarlier(conv) }, 'Show earlier messages') : '',
        ...state.messages.map(buildMessage));
    el.chatScroll.scrollTop = el.chatScroll.scrollHeight;
}

const copyText = (text) => navigator.clipboard.writeText(text);

/** An answer with its formatting; what a person wrote, exactly as it is. */
function showContent(content, m) {
    if (m.role === 'assistant') Markdown.show(content, m.content, { onCopy: copyText });
    else content.textContent = m.content;
}

/** Brings an answer up to date while it is written. Who has scrolled up to read stays there. */
function showProgress(m) {
    const element = drawn.get(m);
    if (!element.isConnected) return; // another conversation is open
    const { scrollHeight, scrollTop, clientHeight } = el.chatScroll;
    const content = element.querySelector('.content');
    if (m.content) showContent(content, m);
    else if (m.reasoning) content.querySelector('.thinking').textContent = 'Thinking…';
    if (scrollHeight - scrollTop - clientHeight < 80) el.chatScroll.scrollTop = el.chatScroll.scrollHeight;
}

function buildMessage(m, index) {
    const action = (title, sign, click) => h('button', { class: 'msg-action', title, click }, sign);
    const isLast = index === state.messages.length - 1;
    const canAsk = canAskExperts && m.content && !m.review && !(isLast && writing.has(state.currentId));
    const content = h('div', { class: m.role === 'assistant' ? 'content md' : 'content' });
    if (isLast && writing.has(state.currentId) && !m.content) {
        content.append(h('span', { class: 'typing' }, h('span', {}), h('span', {}), h('span', {})), h('span', { class: 'thinking' }));
    } else {
        showContent(content, m);
        if (m.sources) Sources.number(content, m.sources);
    }
    const about = [m.model, m.tokens && `${m.tokens} tokens`, m.seconds && `${m.seconds.toFixed(1)} s`];
    const element = h('div', { class: 'message ' + m.role },
        h('div', { class: 'role' }, m.role === 'user' ? 'You' : m.assistant ? `🧩 ${m.assistant.name}` : 'Assistant'),
        m.reasoning && h('details', { class: 'reasoning' }, h('summary', {}, 'Reasoning'), m.reasoning),
        content,
        m.sources && m.content && Sources.list(m.sources, m.workspace, m.searched),
        m.memories && m.content && Memory.used(m.memories, currentOne()?.workspace || el.workspaceSelect.value),
        m.attachments?.length > 0 && h('div', { class: 'message-meta' },
            m.attachments.map((a) => h('span', {}, '📎 ' + a.name))),
        m.note && h('div', { class: 'note' }, m.note, ' ',
            m.login && h('a', { href: LOGIN }, 'Sign in'),
            isLast && !m.login && !m.content && h('button', { click: () => regenerate(index) }, 'Try again')),
        m.model && h('div', { class: 'message-meta' }, about.filter(Boolean).join(' · ')),
        canRate(m, isLast) && rateAnswer(m),
        canAsk && m.role === 'assistant' && h('button', { class: 'ask-expert', title: 'Ask an expert', click: () => askExpert(index) }, '🙋 Ask an expert'),
        m.review && reviews.has(m.review) && Experts.outcome(reviews.get(m.review)),
        before.has(m) && Experts.before(before.get(m)),
        h('div', { class: 'message-actions' },
            m.versions?.length > 1 && versionsOf(m, action),
            action('Copy', '📋', () => copyText(m.content)),
            m.role === 'assistant' && action('Regenerate', '↻', () => regenerate(index)),
            m.role === 'user' && m.content && Memory.isOn() && action('Remember this', '🧠', () => Memory.open({ text: m.content, conversation: isKept(currentOne()) && currentOne().id })),
            canAsk && m.role === 'user' && action('Ask an expert', '🙋', () => askExpert(index)),
            m.role === 'user' && action('Edit', '✎', () => editMessage(index))));
    drawn.set(m, element);
    return element;
}

/** ‹ 2/3 ›: which of the questions or answers in this place is shown. */
function versionsOf(m, action) {
    const at = m.versions.indexOf(m.number);
    const arrow = (title, sign, to) => {
        const button = action(title, sign, () => showVersion(to));
        button.disabled = to === undefined;
        return button;
    };
    return h('span', { class: 'versions' }, arrow('The one before', '‹', m.versions[at - 1]), `${at + 1}/${m.versions.length}`, arrow('The next one', '›', m.versions[at + 1]));
}

// -----------------------------------------------------------------------------
// Questions to an expert of the organisation (ask-expert.js)
// -----------------------------------------------------------------------------
const canAskExperts = Boolean(document.body.dataset.user); // an expert answers a person

/** The form for an answer, with the question before it, or for a question. */
async function askExpert(index) {
    const { messages, currentId } = state;
    const m = messages[index];
    const isAnswer = m.role === 'assistant';
    const question = isAnswer ? messages.slice(0, index).findLast((q) => q.role === 'user') : m;
    try {
        const item = await Experts.ask({ question: question?.content, aiAnswer: isAnswer ? m.content : '', model: (isAnswer && m.model) || '', workspace: el.workspaceSelect.value });
        if (!item) return;
        m.review = item.item_id;
        reviews.set(item.item_id, item);
        keepMarks(m);
        if (state.currentId === currentId) renderMessages();
    } catch (e) {
        el.inputHint.textContent = `The experts can't be asked: ${e.message}.`;
    }
}

// -----------------------------------------------------------------------------
// Whether an answer helped
// -----------------------------------------------------------------------------
const REASONS = { wrong: "It's wrong", outdated: 'Out of date', incomplete: 'Something is missing', unclear: 'Hard to understand', refused: "It didn't answer", other: 'Something else' };
const canRate = (m, isLast) => canAskExperts && m.role === 'assistant' && m.request && m.content && !(isLast && writing.has(state.currentId));

/**
 * 👍 and 👎 under an answer, and after 👎 why, for who wants to say. Only that
 * is sent: no question and no answer. For an answer that the Coordinator keeps
 * there is a tick beside it, with which administrators may read both.
 */
function rateAnswer(m) {
    const why = h('span', { class: 'rating-reasons' });
    const allow = h('span', {});
    const conv = state.conversations.find((c) => c.messages.includes(m));
    const canAllow = conv && isKept(conv) && m.number;
    const send = async (helpful, reason, example = m.example) => {
        const allowed = helpful !== null && canAllow && example === true;
        await Experts.call('PUT', `/ratings/answers/${m.request}`, { helpful, reason, example: allowed ? { conversation_id: conv.id, number: m.number } : undefined });
        Object.assign(m, { rating: helpful ?? undefined, reason, example: allowed || undefined });
        keepMarks(m);
        show();
    };
    function show() {
        why.replaceChildren(...(m.rating !== false ? [] : Object.entries(REASONS).map(([reason, label]) => {
            const chosen = m.reason === reason;
            return h('button', { type: 'button', 'aria-pressed': String(chosen), click: (e) => {
                send(false, chosen ? undefined : reason).catch((err) => { e.target.title = `Not saved: ${err.message}.`; });
            } }, label);
        })));
        const rated = canAllow && m.rating !== undefined;
        if (!rated) allow.replaceChildren();
        else if (!allow.firstChild) allow.append(RatingExamples.tick(m, (yes) => send(m.rating, m.reason, yes)));
    }
    show();
    return h('div', { class: 'rating' }, Experts.thumbs(m.rating, (helpful) => send(helpful)), why, allow);
}

/**
 * Shows under a question what experts answered to a similar one before. It
 * stays apart from the model's answer, and the model isn't given it. This
 * browser doesn't keep it: whoever it comes from can take it back.
 */
async function lookUp(m) {
    if (!canAskExperts || !m.content) return;
    try {
        const { found } = await Experts.call('POST', '/knowledge/search', { question: m.content.slice(0, 50000) }, el.workspaceSelect.value);
        if (!found.length) return;
        before.set(m, found);
        const { scrollHeight, scrollTop, clientHeight } = el.chatScroll;
        drawn.get(m)?.querySelector('.message-actions').before(Experts.before(found));
        if (scrollHeight - scrollTop - clientHeight < 80) el.chatScroll.scrollTop = el.chatScroll.scrollHeight;
    } catch { /* the chat works without it */ }
}

/** Reads what has become of the questions in this conversation, and shows what is new. */
async function loadReviews() {
    if (document.hidden) return;
    const { messages } = state;
    const wanted = messages.filter((m) => m.review && (!reviews.has(m.review) || Experts.isOpen(reviews.get(m.review))));
    let isNew = false;
    for (const m of wanted) {
        const before = JSON.stringify(reviews.get(m.review));
        try { reviews.set(m.review, await Experts.call('GET', `/reviews/${m.review}`)); } catch (e) {
            if (e.status !== 404) continue; // it is tried again
            delete m.review; // the person deleted it
        }
        isNew ||= JSON.stringify(reviews.get(m.review)) !== before;
    }
    if (isNew && state.messages === messages && !writing.has(state.currentId)) {
        const { scrollTop } = el.chatScroll;
        renderMessages();
        el.chatScroll.scrollTop = scrollTop;
    }
}

/** For an expert: how many questions wait for their answer, next to the way there. */
async function showExpertsLink() {
    const link = document.getElementById('experts-link');
    link.hidden = !canAskExperts;
    if (!canAskExperts) return;
    const count = async () => {
        if (document.hidden) return;
        try {
            const { reviews: mine, next } = await Experts.call('GET', '/reviews?list=assigned&limit=20');
            link.replaceChildren('🙋 Questions to experts ', mine.length ? h('b', {}, next ? '20+' : String(mine.length)) : '');
        } catch { /* it is asked again */ }
    };
    try { await Experts.call('GET', '/reviews/me'); } catch { return; } // answers for no subject
    await count();
    setInterval(count, 60000);
}

// -----------------------------------------------------------------------------
// Attachments
// -----------------------------------------------------------------------------
el.attachBtn.addEventListener('click', () => el.fileInput.click());
el.fileInput.addEventListener('change', handleFiles);

async function handleFiles(e) {
    const files = Array.from(e.target.files || []);
    e.target.value = '';
    const notes = [];
    for (const file of files) {
        el.inputHint.textContent = `Reading ${file.name}…`;
        try {
            const read = await readFile(file);
            state.attachments.push(read);
            if (read.note) notes.push(`${file.name}: ${read.note}`);
        } catch (err) {
            notes.push(`${file.name} can't be used: ${err.message}`);
        }
    }
    el.inputHint.textContent = notes.join('. ');
    renderAttachments();
}

/** A file, as a message has it. Throws when there is nothing a model could read. */
async function readFile(file) {
    const { name } = file;
    if (file.type.startsWith('image/')) return { name, dataUrl: await readAsDataURL(file) };
    if (!/\.(pdf|docx|xlsx|pptx|odt|ods|odp|txt|md|csv|json|py|js|ts|html|css|yaml|yml|xml)$/i.test(name)) throw new Error('only pictures, PDF, office documents and text files');
    const body = new FormData();
    body.append('file', file);
    const r = await fetch('/ui/attachments/extract', { method: 'POST', body });
    const { text, error, detail, note } = await r.json();
    if (!text) throw new Error(error || detail || 'there is no text in it');
    return { name, text, note };
}

function readAsDataURL(file) {
    return new Promise((res, rej) => {
        const fr = new FileReader();
        fr.onload = () => res(fr.result);
        fr.onerror = rej;
        fr.readAsDataURL(file);
    });
}

function renderAttachments() {
    el.attachmentsPreview.replaceChildren(...state.attachments.map((a, i) => h('div', { class: 'attachment-chip' },
        (a.dataUrl ? '🖼 ' : '📄 ') + a.name,
        h('button', { title: 'Remove', click: () => { state.attachments.splice(i, 1); renderAttachments(); } }, '✕'))));
}

// -----------------------------------------------------------------------------
// Voice (MediaRecorder → /ui/voice/transcribe)
// -----------------------------------------------------------------------------
let mediaRecorder = null;
let audioChunks = [];

// No microphone when the module speech is off
el.voiceBtn?.addEventListener('click', async () => {
    if (mediaRecorder && mediaRecorder.state === 'recording') {
        mediaRecorder.stop();
        return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
        el.inputHint.textContent = 'Microphone not supported in this browser.';
        return;
    }
    try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        mediaRecorder = new MediaRecorder(stream);
        audioChunks = [];
        mediaRecorder.ondataavailable = e => audioChunks.push(e.data);
        mediaRecorder.onstop = async () => {
            el.voiceBtn.classList.remove('recording');
            stream.getTracks().forEach(t => t.stop());
            const blob = new Blob(audioChunks, { type: 'audio/webm' });
            await transcribe(blob);
        };
        mediaRecorder.start();
        el.voiceBtn.classList.add('recording');
        el.inputHint.textContent = 'Recording… click 🎤 again to stop.';
    } catch (e) {
        el.inputHint.textContent = 'Microphone permission denied.';
    }
});

async function transcribe(blob) {
    el.inputHint.textContent = 'Transcribing…';
    const fd = new FormData();
    fd.append('file', blob, 'speech.webm');
    try {
        const r = await fetch('/ui/voice/transcribe', { method: 'POST', body: fd });
        if (!r.ok) throw new Error(await r.text());
        const d = await r.json();
        if (d.text) {
            el.messageInput.value = (el.messageInput.value + ' ' + d.text).trim();
            el.messageInput.style.height = 'auto';
            el.messageInput.style.height = Math.min(el.messageInput.scrollHeight, 160) + 'px';
        }
    } catch (e) {
        el.inputHint.textContent = 'Transcription failed: ' + e.message;
    } finally {
        setTimeout(() => { el.inputHint.textContent = ''; }, 2000);
    }
}

// -----------------------------------------------------------------------------
// Who answers
// -----------------------------------------------------------------------------
const LOGIN = '/auth/login?next=/chat';

/** Says in which workspace a request is, when the person can choose. */
const workspaceHeader = () => (el.workspaceSelect.value ? { 'X-NETTRADES-Workspace': el.workspaceSelect.value } : {});

/**
 * The menu of workspaces, for somebody who is in more than one: each can have
 * its own rule for the models. The first time it is the organisation's
 * default one, as for the Coordinator.
 */
async function loadWorkspaces() {
    if (!document.body.dataset.user) return;
    let me;
    try { me = await Experts.call('GET', '/identity/me'); } catch { return; } // the Coordinator then decides
    document.getElementById('keys-link').hidden = false;
    document.getElementById('workflows-link').hidden = false;
    document.getElementById('documents-link').hidden = false;
    documentsAllowed = true;
    showTools();
    // The way to the page of those who manage a workspace.
    document.getElementById('workspaces-link').hidden = !Object.values(me.workspaces).includes('admin');
    const all = Object.entries(me.workspace_names);
    const load = (id) => Promise.all([Memory.load(id), Assistants.load(id), Projects.load(id, me.principal_id), WebChat.load(id)]);
    if (all.length < 2) { await load(all[0]?.[0]); return; }
    el.workspaceSelect.replaceChildren(...all.map(([id, name]) => h('option', { value: id }, name)));
    el.workspaceSelect.value = localStorage.getItem('nettrades-workspace') || me.default_workspace_id;
    if (el.workspaceSelect.selectedIndex < 0) el.workspaceSelect.selectedIndex = 0;
    el.workspaceSelect.hidden = false;
    await load(el.workspaceSelect.value);
}

el.workspaceSelect.addEventListener('change', () => {
    localStorage.setItem('nettrades-workspace', el.workspaceSelect.value);
    loadModels();
    Memory.load(el.workspaceSelect.value);
    Assistants.load(el.workspaceSelect.value);
    Projects.load(el.workspaceSelect.value);
    WebChat.load(el.workspaceSelect.value);
    // An assistant and a project are there in their own workspace only.
    if (!state.messages.length && (currentOne()?.assistant || currentOne()?.project)) { Object.assign(currentOne(), { assistant: null, project: null }); renderMessages(); }
    // A conversation stays in the workspace it was begun in.
    if (state.onCoordinator && currentOne()?.workspace) newChat();
    else showKept();
});

/**
 * The switch for answers from the documents of the workspace. The agents
 * don't have it: they look things up by themselves. A chat that searches the
 * web has none of it, and no files.
 */
let documentsAllowed = false;
const fromDocuments = () => documentsAllowed && !currentOne()?.web && el.modelSelect.value !== 'agents' && localStorage.getItem('nettrades-documents') === 'on';
function showTools() {
    const conv = currentOne();
    if (conv?.web && el.modelSelect.value === 'agents') el.modelSelect.value = ''; // they don't search the web
    const agents = el.modelSelect.value === 'agents';
    WebChat.show(conv, state.onCoordinator && !conv?.unrecorded && !agents);
    el.attachBtn.hidden = Boolean(conv?.web);
    el.documentsBtn.hidden = !documentsAllowed || agents || Boolean(conv?.web);
    el.documentsBtn.setAttribute('aria-pressed', String(fromDocuments()));
}
el.documentsBtn.addEventListener('click', () => {
    localStorage.setItem('nettrades-documents', fromDocuments() ? 'off' : 'on');
    showTools();
});

WebChat.onPress(() => {
    const conv = currentOne();
    // Before its first question a chat is nothing yet. Later it stays what it is.
    if (state.messages.length) { newChat(); currentOne().web = true; } else conv.web = !conv.web;
    if (currentOne().web) {
        Object.assign(currentOne(), { assistant: null, project: null });
        state.attachments = [];
        renderAttachments();
    }
    sidebar.show();
    renderMessages();
    el.messageInput.focus();
});

/**
 * The menu: the model that answers when a person chooses none, the others
 * that the administrator lets them choose from, and the agents.
 */
async function loadModels() {
    let list = {};
    try {
        const r = await fetch('/ui/models', { headers: workspaceHeader() });
        if (r.status === 401) { askToLogIn(); return; }
        if (r.ok) list = await r.json();
    } catch { /* the answer to a question will say what is wrong */ }
    const standard = list.default_model;
    const others = (list.data || []).map((m) => m.id).filter((id) => id !== standard);
    const label = (id) => (id === 'auto' ? '⚡ Automatic' : id);
    el.modelSelect.replaceChildren(
        h('optgroup', { label: 'Models' },
            h('option', { value: '' }, standard ? `${label(standard)} (default)` : 'Default model'),
            others.map((id) => h('option', { value: `model:${id}` }, label(id)))),
        h('optgroup', { label: 'Agents' }, h('option', { value: 'agents' }, '🤖 Agents')));
    // The last choice, unless the administrator doesn't offer it any more.
    el.modelSelect.value = localStorage.getItem('nettrades-model') || '';
    if (el.modelSelect.selectedIndex < 0) el.modelSelect.value = '';
    showTools();
}

el.modelSelect.addEventListener('change', () => {
    localStorage.setItem('nettrades-model', el.modelSelect.value);
    showTools();
    // The agents answer by themselves, without an assistant.
    const conv = currentOne();
    const assistantWas = assistantOf(conv);
    if (el.modelSelect.value === 'agents' && assistantOf(conv)) conv.assistant = null;
    if (assistantWas || conv?.project) renderMessages();
});

/** What the menu says, as part of a question. */
function chosen(assistant) {
    const { value } = el.modelSelect;
    if (currentOne()?.web) return { web: true, ...(value.startsWith('model:') && { model: value.slice('model:'.length) }) };
    if (value === 'agents' && !assistant) return { agents: true };
    return { ...(value.startsWith('model:') && { model: value.slice('model:'.length) }), ...(fromDocuments() && { documents: true }), ...(assistant && { assistant: assistant.id }) };
}

/** The assistant that a conversation is with: what the person chose, or else the one that answered last. */
const assistantOf = (conv) => (conv?.assistant === undefined ? conv?.messages.findLast((m) => m.role === 'assistant')?.assistant : conv.assistant);

document.getElementById('assistants-open').addEventListener('click', () => Assistants.open({ use(assistant) {
    if (el.modelSelect.value === 'agents') { el.modelSelect.value = ''; showTools(); }
    newChat();
    currentOne().assistant = assistant;
    renderMessages();
    closeSidebar();
} }));

document.getElementById('projects-open').addEventListener('click', () => Projects.open({
    use(project) {
        // Only the Coordinator gives an answer what the project has.
        if (!state.onCoordinator) { say("The Coordinator can't keep conversations now, and a chat in a project needs that. Try again later."); return; }
        newChat();
        currentOne().project = project;
        renderMessages();
        closeSidebar();
    },
    read(c) {
        if (!state.conversations.some((k) => k.id === c.conversation_id)) state.conversations.push(fromList(c));
        switchChat(c.conversation_id);
        closeSidebar();
    },
}));

/** The chat is only for people who are signed in, and nobody is. */
function askToLogIn() {
    el.modelSelect.hidden = true;
    for (const part of [el.messageInput, el.documentsBtn, el.attachBtn, el.voiceBtn, el.sendBtn]) if (part) part.disabled = true;
    el.messageInput.placeholder = 'Sign in to chat';
    el.emptyState.querySelector('.chips').replaceChildren(h('a', { href: LOGIN, class: 'login-link' }, 'Sign in to chat'));
}

// -----------------------------------------------------------------------------
// Send / stop / regenerate / edit
// -----------------------------------------------------------------------------
el.sendBtn.addEventListener('click', () => {
    const answerBeingWritten = writing.get(state.currentId);
    if (answerBeingWritten) answerBeingWritten.abort();
    else sendMessage();
});

el.messageInput.addEventListener('keydown', e => {
    // While Chinese, Japanese or Korean text is being composed, Enter chooses
    // a word (229 is what some systems report for it).
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
        e.preventDefault();
        sendMessage();
    }
});
el.messageInput.addEventListener('input', () => {
    el.messageInput.style.height = 'auto';
    el.messageInput.style.height = Math.min(el.messageInput.scrollHeight, 160) + 'px';
});

/**
 * The conversation as a model takes it, without answers that failed. A
 * question that got no answer is joined with the next one, because many
 * models refuse two messages in a row from the same side.
 */
function toSend(messages) {
    const out = [];
    for (const m of messages) {
        const parts = Conversations.partsOf(m);
        const last = out.at(-1);
        if (last?.role === m.role) last.parts.push(...parts);
        else if (parts.length) out.push({ role: m.role, parts });
    }
    return out.map(({ role, parts }) => ({
        role,
        content: parts.every((p) => p.type === 'text') ? parts.map((p) => p.text).join('\n\n') : parts,
    }));
}

function sendMessage() {
    const text = el.messageInput.value.trim();
    const { attachments, messages } = state;
    if ((!text && !attachments.length) || writing.has(state.currentId)) return;
    const conv = currentOne();
    if (conv.unread) return; // it is being read
    messages.push({ role: 'user', content: text, attachments });
    if (conv.title === NEW) el.chatTitle.textContent = conv.title = (text || attachments[0].name).slice(0, 40);
    state.attachments = [];
    renderAttachments();
    el.messageInput.value = '';
    el.messageInput.style.height = 'auto';
    el.messageInput.focus();
    lookUp(messages.at(-1));
    answer();
}

// Closing the page ends its requests, and it can still keep why.
let leaving = false;
window.addEventListener('pagehide', () => { leaving = true; });
window.addEventListener('pageshow', () => { leaving = false; });

/**
 * Asks for an answer to the conversation on the screen, and shows it as it is
 * written. It goes on when the person opens another conversation meanwhile.
 */
async function answer() {
    const { messages } = state;
    const conv = currentOne();
    conv.assistant = assistantOf(conv) || null; // an answer that fails doesn't end it
    const question = { system_prompt: systemPromptInput.value.trim() || undefined, ...chosen(conv.assistant) };
    const stored = state.onCoordinator && !conv.unrecorded;
    if (stored) Object.assign(question, Conversations.question(messages));
    else question.messages = toSend(messages);
    // Not in a chat without a record, and the agents don't take it.
    if (stored && !question.agents && !conv.web && Memory.isOn()) question.memory = true;
    // What stands in this place already gets another version beside it.
    const isAnother = !question.messages.length || Boolean(conv.edited);
    conv.edited = false;
    const m = { role: 'assistant', content: '', model: question.agents ? 'Agents' : undefined };
    if (question.documents) m.workspace = el.workspaceSelect.value;
    const stop = new AbortController();
    messages.push(m);
    writing.set(conv.id, stop);
    saveConversations();
    sidebar.endSearch();
    sidebar.show();
    renderMessages();
    const start = performance.now();
    try {
        if (stored) {
            if (!isKept(conv)) await keepOnCoordinator(conv, stop);
            question.conversation.id = conv.id;
        }
        const r = await fetch('/ui/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', ...workspaceHeader() },
            body: JSON.stringify(question),
            signal: stop.signal,
        });
        if (!r.ok) throw new Error(await whyNot(r, m));
        m.request = r.headers.get('X-Request-Id') || undefined;
        await read(r.body.getReader(), m);
        m.seconds = (performance.now() - start) / 1000;
        if (!m.content) m.note ||= 'The model gave no answer.';
        // The rule has changed since the menu was made.
        if (question.model && !question.assistant && question.model !== 'auto' && m.model && m.model !== question.model) loadModels();
    } catch (e) {
        const why = leaving ? 'this page was closed' : e instanceof TypeError ? 'the connection was lost' : e.message;
        if (e.name === 'AbortError') m.note = 'Stopped';
        else m.note = `${m.content ? 'The answer stopped' : 'No answer'}: ${why.replace(/\.?$/, '.')}`;
    }
    writing.delete(conv.id);
    saveConversations();
    // Where the numbers or the other versions aren't known, the Coordinator has them.
    if (isKept(conv) && !m.login && (isAnother || !m.number)) {
        const { note } = m;
        await readAgain(conv);
        const last = conv.messages.at(-1);
        if (note && last?.role === 'assistant' && last.note) last.note = note; // it says more
    }
    if (state.currentId !== conv.id) return;
    renderMessages();
    SessionRating.after(conv);
}

/** Makes the conversation on the Coordinator, when its first question is asked. */
async function keepOnCoordinator(conv, stop) {
    const made = await Conversations.call('POST', '', { ...(conv.project && { project: conv.project }), ...(conv.web && { web: true }) }, el.workspaceSelect.value);
    const isShown = state.currentId === conv.id;
    writing.delete(conv.id);
    conv.id = made.conversation_id;
    conv.workspace = made.workspace_id;
    writing.set(conv.id, stop);
    if (isShown) state.currentId = conv.id;
    sidebar.show();
}

/** Why there is no answer, to go on "No answer: ". */
async function whyNot(r, m) {
    if (r.status === 401) {
        m.login = true;
        return 'you are not signed in any more';
    }
    const { error, detail, nettrades } = await r.json().catch(() => ({}));
    if (nettrades?.conversation) numbered(nettrades.conversation, m);
    if (error?.code === 'model_not_allowed') {
        loadModels();
        return "this model isn't offered any more. The menu at the top has the ones you can choose from";
    }
    if (error?.code === 'assistant_not_found') return 'this assistant was deleted, or isn\'t shared with you any more. Press ✕ beside its name to go on without it';
    if (error?.code === 'project_not_found') return 'you aren\'t in this project any more, or it was deleted. Press ✕ beside its name to go on without it';
    // An RPC cluster that is away for a moment says itself why, and when to ask again.
    if (error?.type === 'no_placement' && error.code !== 'cluster_recovering') return `nothing can answer right now (${error.message}). If it stays like this, your administrator can help`;
    return error?.message || (typeof detail === 'string' && detail) || `HTTP ${r.status}`;
}

/** Reads an answer and shows it as it arrives. Throws when its end is missing. */
async function read(reader, m) {
    const decoder = new TextDecoder();
    let rest = '';
    let ended = false;
    for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        const lines = (rest + decoder.decode(value, { stream: true })).split('\n');
        rest = lines.pop();
        for (const line of lines) {
            const data = line.startsWith('data:') && line.slice(5).trim();
            if (data === '[DONE]') ended = true;
            else if (data) ended = add(JSON.parse(data), m) || ended;
        }
        showProgress(m);
    }
    if (!ended) throw new Error('the connection was lost');
}

/** Adds one piece to an answer. True when nothing more will be written. */
function add(piece, m) {
    if (piece.error) throw new Error(piece.error.message);
    if (piece.nettrades?.conversation) numbered(piece.nettrades.conversation, m);
    if (piece.nettrades?.sources) m.sources = piece.nettrades.sources;
    if (piece.nettrades?.searched) m.searched = piece.nettrades.searched;
    if (piece.nettrades?.memories) m.memories = piece.nettrades.memories;
    if (piece.nettrades?.assistant) m.assistant = piece.nettrades.assistant;
    const choice = piece.choices?.[0];
    const delta = choice?.delta || {};
    if (delta.content) m.content += delta.content;
    const thought = delta.reasoning_content || delta.reasoning;
    if (thought) m.reasoning = (m.reasoning || '') + thought;
    if (piece.model) m.model = piece.model;
    if (piece.usage) m.tokens = piece.usage.completion_tokens;
    if (choice?.finish_reason === 'length') {
        m.note = Conversations.CUT_OFF;
    }
    return Boolean(choice?.finish_reason);
}

/** The Coordinator says which numbers a question and its answer have, and whether the answer is stored. */
function numbered({ question, answer: number, kept }, m) {
    const { messages } = state.conversations.find((c) => c.messages.includes(m));
    Object.assign(m, { number, parent: question });
    messages[messages.indexOf(m) - 1].number = question;
    if (kept === false) m.note = "The Coordinator couldn't store this answer. Copy it if you need it.";
}

/** Goes back to before an answer and asks for another one. */
function regenerate(index) {
    if (writing.has(state.currentId)) return;
    state.messages.length = index;
    answer();
}

/** Takes a message back to change it. What followed it goes too. */
async function editMessage(index) {
    if (writing.has(state.currentId)) return;
    const conv = currentOne();
    const m = state.messages[index];
    if (m.number && m.attachments?.length) {
        // The Coordinator has what is in the files.
        try { m.attachments = Conversations.attachments(await Conversations.call('GET', `/${conv.id}/messages/${m.number}`)); } catch (e) { say(`The files can't be read: ${e.message}.`); return; }
        if (currentOne() !== conv) return;
    }
    conv.edited = Boolean(m.number);
    el.messageInput.value = m.content;
    state.attachments = (m.attachments || []).filter((a) => a.dataUrl || a.text);
    state.messages.length = index;
    saveConversations();
    renderMessages();
    renderAttachments();
    el.messageInput.focus();
}

function usePrompt(text) {
    el.messageInput.value = text;
    el.messageInput.focus();
}

// -----------------------------------------------------------------------------
// Init
// -----------------------------------------------------------------------------
async function checkHealth() {
    try {
        const r = await fetch('/ui/health');
        el.statusText.textContent = r.ok ? 'Online' : 'Offline';
    } catch { el.statusText.textContent = 'Offline'; }
}

document.addEventListener('DOMContentLoaded', async () => {
    document.getElementById('version-text').textContent = 'v' + document.body.dataset.version;
    document.getElementById('new-chat').addEventListener('click', () => newChat());
    document.getElementById('new-unrecorded').addEventListener('click', () => newChat(true, true));
    document.getElementById('export-chat').addEventListener('click', exportChat);
    document.getElementById('download-all').addEventListener('click', downloadAll);
    document.getElementById('delete-all').addEventListener('click', deleteAll);
    el.emptyState.querySelectorAll('.chip').forEach((c) => c.addEventListener('click', () => usePrompt(c.dataset.prompt)));
    showUser();
    await loadWorkspaces();
    await loadModels();
    await loadConversations();
    await checkHealth();
    setInterval(checkHealth, 30000);
    setInterval(loadReviews, 30000);
    showExpertsLink();
    el.messageInput.focus();
});
