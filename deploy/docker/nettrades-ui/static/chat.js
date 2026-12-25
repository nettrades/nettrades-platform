// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/chat.js
// PURPOSE:
//   The chat (templates/index.html): the conversations, which this browser
//   keeps, the messages, files and speech, and the answers, which arrive as
//   they are written.
//
//   What a model wrote is shown by Markdown.show (markdown.js, the same as in
//   the Launcher), and all else is set as text (dom.js). Nothing is ever read
//   as HTML.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, Markdown */
'use strict';

const state = {
    conversations: [],
    currentId: null,
    messages: [],
    attachments: [],      // {type:'image'|'text', name, dataUrl?, text?}
    isStreaming: false,
    abortController: null,
    model: null,
};

const el = {
    sidebar: document.getElementById('sidebar'),
    sidebarOverlay: document.getElementById('sidebar-overlay'),
    conversations: document.getElementById('conversations'),
    chatScroll: document.getElementById('chat-scroll'),
    emptyState: document.getElementById('empty-state'),
    chatTitle: document.getElementById('chat-title'),
    modelSelect: document.getElementById('model-select'),
    activeModelLabel: document.getElementById('active-model-label'),
    messageInput: document.getElementById('message-input'),
    sendBtn: document.getElementById('send-btn'),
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
        slot.replaceChildren(h('a', { href: '/admin/login?next=/', class: 'login-link' }, 'Log in'));
        return;
    }
    const menu = h('div', { class: 'user-menu-dropdown' },
        admin && h('a', { href: '/admin' }, 'Admin console'),
        h('a', { href: '/admin/logout' }, 'Log out'));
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
// Conversations (localStorage)
// -----------------------------------------------------------------------------
function loadConversations() {
    try {
        state.conversations = JSON.parse(localStorage.getItem('nettrades-conv') || '[]');
    } catch { state.conversations = []; }
    if (!state.conversations.length) newChat(false);
    else switchChat(state.conversations[0].id);
    renderConversations();
}

function saveConversations() {
    localStorage.setItem('nettrades-conv', JSON.stringify(state.conversations));
}

function renderConversations() {
    el.conversations.replaceChildren(...state.conversations.map((c) => h('div', {
        class: 'conv-item' + (c.id === state.currentId ? ' active' : ''),
        title: c.title || 'New chat',
        click: () => { switchChat(c.id); closeSidebar(); },
    }, c.title || 'New chat')));
}

function newChat(switchTo = true) {
    const conv = {
        id: 'c' + Date.now(),
        title: 'New chat',
        messages: [],
        threadId: crypto.randomUUID(),
        createdAt: Date.now(),
    };
    state.conversations.unshift(conv);
    state.currentId = conv.id;
    state.messages = [];
    state.attachments = [];
    saveConversations();
    renderConversations();
    if (switchTo) {
        el.chatTitle.textContent = 'New chat';
        renderMessages();
        renderAttachments();
        el.messageInput.focus();
    }
}

function switchChat(id) {
    const conv = state.conversations.find(c => c.id === id);
    if (!conv) return;
    state.currentId = id;
    state.messages = conv.messages || [];
    state.attachments = [];
    el.chatTitle.textContent = conv.title || 'New chat';
    renderConversations();
    renderMessages();
    renderAttachments();
}

function persistCurrent() {
    const conv = state.conversations.find(c => c.id === state.currentId);
    if (!conv) return;
    conv.messages = state.messages;
    if (conv.title === 'New chat' && state.messages.length) {
        const first = state.messages.find(m => m.role === 'user');
        if (first) conv.title = first.content.slice(0, 40);
        el.chatTitle.textContent = conv.title;
    }
    saveConversations();
    renderConversations();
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

    const blob = new Blob([md], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `nettrades-chat-${Date.now()}.md`;
    a.click();
    URL.revokeObjectURL(url);
    settingsDropdown.classList.remove('open');
}

// -----------------------------------------------------------------------------
// Messages
// -----------------------------------------------------------------------------
function renderMessages() {
    if (!state.messages.length) {
        el.chatScroll.replaceChildren(el.emptyState);
        return;
    }
    el.chatScroll.replaceChildren(...state.messages.map(buildMessage));
    el.chatScroll.scrollTop = el.chatScroll.scrollHeight;
}

const copyText = (text) => navigator.clipboard.writeText(text);

/** An answer with its formatting; what a person wrote, exactly as it is. */
function showContent(content, m) {
    if (m.role === 'assistant') Markdown.show(content, m.content, { onCopy: copyText });
    else content.textContent = m.content;
}

function buildMessage(m, index) {
    const action = (title, sign, click) => h('button', { class: 'msg-action', title, click }, sign);
    const content = h('div', { class: m.role === 'assistant' ? 'content md' : 'content' });
    showContent(content, m);
    const meta = m.meta || {};
    return h('div', { class: 'message ' + m.role },
        h('div', { class: 'role' }, m.role === 'user' ? 'You' : 'Assistant'),
        m.reasoning && h('details', { class: 'reasoning' }, h('summary', {}, 'Reasoning'), m.reasoning),
        content,
        m.attachments && m.attachments.length > 0 && h('div', { class: 'message-meta' },
            m.attachments.map((a) => h('span', {}, '📎 ' + a.name))),
        m.meta && h('div', { class: 'message-meta' },
            (meta.tokens ? `${meta.tokens} tokens · ` : '') + (meta.latency ? `${meta.latency} ms` : '')),
        h('div', { class: 'message-actions' },
            action('Copy', '📋', () => copyText(m.content)),
            m.role === 'assistant' && action('Regenerate', '↻', () => regenerate(index)),
            m.role === 'user' && action('Edit', '✎', () => editMessage(index))));
}

// -----------------------------------------------------------------------------
// Attachments
// -----------------------------------------------------------------------------
el.attachBtn.addEventListener('click', () => el.fileInput.click());
el.fileInput.addEventListener('change', handleFiles);

async function handleFiles(e) {
    const files = Array.from(e.target.files || []);
    e.target.value = '';
    for (const file of files) {
        if (file.type.startsWith('image/')) {
            const dataUrl = await readAsDataURL(file);
            state.attachments.push({ type: 'image', name: file.name, dataUrl });
        } else if (file.name.toLowerCase().endsWith('.pdf') ||
                   /\.(txt|md|csv|json|py|js|ts|html|css|yaml|yml|xml)$/i.test(file.name)) {
            const fd = new FormData();
            fd.append('file', file);
            el.inputHint.textContent = `Extracting ${file.name}…`;
            try {
                const r = await fetch('/api/attachments/extract', { method: 'POST', body: fd });
                const d = await r.json();
                if (d.text) state.attachments.push({ type: 'text', name: file.name, text: d.text });
                else el.inputHint.textContent = d.error || 'Extraction failed';
            } catch (err) {
                el.inputHint.textContent = 'Extraction failed: ' + err.message;
            } finally {
                el.inputHint.textContent = '';
            }
        }
    }
    renderAttachments();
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
        (a.type === 'image' ? '🖼 ' : '📄 ') + a.name,
        h('button', { title: 'Remove', click: () => { state.attachments.splice(i, 1); renderAttachments(); } }, '✕'))));
}

// -----------------------------------------------------------------------------
// Voice (MediaRecorder → /api/voice/transcribe)
// -----------------------------------------------------------------------------
let mediaRecorder = null;
let audioChunks = [];

el.voiceBtn.addEventListener('click', async () => {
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
        const r = await fetch('/api/voice/transcribe', { method: 'POST', body: fd });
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
// Send / stop / regenerate / edit
// -----------------------------------------------------------------------------
el.sendBtn.addEventListener('click', () => {
    if (state.isStreaming) {
        state.abortController?.abort();
        return;
    }
    sendMessage();
});

el.messageInput.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
    }
});
el.messageInput.addEventListener('input', () => {
    el.messageInput.style.height = 'auto';
    el.messageInput.style.height = Math.min(el.messageInput.scrollHeight, 160) + 'px';
});

async function sendMessage() {
    const text = el.messageInput.value.trim();
    if (!text && !state.attachments.length) return;
    if (state.isStreaming) return;

    // Note: When sending, we append to the current message array.
    // This is the "live" branch.

    const userMsg = {
        role: 'user',
        content: text,
        attachments: state.attachments.map(a => ({ name: a.name, type: a.type })),
    };
    state.messages.push(userMsg);

    // Build the OpenAI content for the API
    const apiContent = [];
    if (text) apiContent.push({ type: 'text', text });
    state.attachments.forEach(a => {
        if (a.type === 'text') apiContent.push({ type: 'text', text: `File: ${a.name}\n${a.text}` });
        else if (a.type === 'image') apiContent.push({ type: 'image_url', image_url: { url: a.dataUrl } });
    });

    el.messageInput.value = '';
    el.messageInput.style.height = 'auto';
    state.attachments = [];
    renderAttachments();
    renderMessages();

    state.isStreaming = true;
    el.sendBtn.classList.add('stop');
    el.sendBtn.textContent = '■';

    const assistantMsg = { role: 'assistant', content: '' };
    state.messages.push(assistantMsg);
    const assistantEl = buildMessage(assistantMsg, state.messages.length - 1);
    el.chatScroll.appendChild(assistantEl);
    const contentEl = assistantEl.querySelector('.content');
    contentEl.append(h('span', { class: 'typing' }, h('span', {}), h('span', {}), h('span', {})));

    state.abortController = new AbortController();
    const start = performance.now();

    const payload = {
        messages: state.messages.slice(0, -1).map((m, i) => ({
            role: m.role,
            content: i === state.messages.length - 2 && Array.isArray(apiContent) && apiContent.length
                ? apiContent
                : m.content,
        })),
        model: state.model,
        thread_id: state.conversations.find(c => c.id === state.currentId)?.threadId,
        stream: true,
        temperature: 0.7,
        max_tokens: 2048,
        system_prompt: systemPromptInput.value.trim() || undefined
    };

    try {
        const resp = await fetch('/api/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
            signal: state.abortController.signal,
        });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);

        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let full = '';
        let reasoning = '';
        let buffer = '';
        let usage = null;

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop();
            for (const line of lines) {
                if (!line.startsWith('data: ')) continue;
                const data = line.slice(6).trim();
                if (data === '[DONE]') continue;
                try {
                    const j = JSON.parse(data);

                    // Catch usage stats from the final chunk
                    if (j.usage) {
                        usage = j.usage;
                    }

                    const delta = j.choices?.[0]?.delta || {};
                    if (delta.reasoning_content) reasoning += delta.reasoning_content;
                    if (delta.content) full += delta.content;
                } catch {}
            }
            assistantMsg.content = full;
            assistantMsg.reasoning = reasoning || undefined;
            showContent(contentEl, assistantMsg);
            el.chatScroll.scrollTop = el.chatScroll.scrollHeight;
        }

        assistantMsg.content = full;
        assistantMsg.reasoning = reasoning || undefined;

        // Build meta object with latency and tokens
        assistantMsg.meta = { latency: Math.round(performance.now() - start) };
        if (usage) {
            assistantMsg.meta.tokens = usage.total_tokens;
            assistantMsg.meta.prompt_tokens = usage.prompt_tokens;
            assistantMsg.meta.completion_tokens = usage.completion_tokens;
        }

        assistantEl.replaceWith(buildMessage(assistantMsg, state.messages.length - 1));
        persistCurrent();
    } catch (e) {
        if (e.name === 'AbortError') {
            assistantMsg.content = full + '\n\n_[stopped]_';
        } else {
            assistantMsg.content = '⚠️ Error: ' + e.message;
        }
        assistantEl.replaceWith(buildMessage(assistantMsg, state.messages.length - 1));
    } finally {
        state.isStreaming = false;
        state.abortController = null;
        el.sendBtn.classList.remove('stop');
        el.sendBtn.textContent = '➤';
        persistCurrent();
        el.messageInput.focus();
    }
}

// Branching logic
function regenerate(index) {
    if (state.isStreaming) return;
    // Truncate the array to discard the current assistant response and everything after it
    state.messages = state.messages.slice(0, index);
    renderMessages();
    // Re-send the last user message to generate a new branch
    sendMessage();
}

function editMessage(index) {
    const m = state.messages[index];
    if (!m) return;
    el.messageInput.value = m.content;
    // Truncate the array to discard the edited message and everything after it
    state.messages = state.messages.slice(0, index);
    renderMessages();
    el.messageInput.focus();
}

function usePrompt(text) {
    el.messageInput.value = text;
    el.messageInput.focus();
}

// -----------------------------------------------------------------------------
// Init
// -----------------------------------------------------------------------------
async function loadModels() {
    try {
        const r = await fetch('/api/models');
        const models = await r.json();
        el.modelSelect.replaceChildren(
            h('optgroup', { label: 'Agents' }, h('option', { value: 'agent-default' }, '🤖 Agent (LangGraph)')),
            h('optgroup', { label: 'Models' }, models.map((m) => h('option', { value: m.id }, m.name))));
        state.model = state.model || models[0]?.id || 'agent-default';
        el.modelSelect.value = state.model;
        el.activeModelLabel.textContent = state.model;
    } catch (e) { console.error(e); }
}

el.modelSelect.addEventListener('change', () => {
    state.model = el.modelSelect.value;
    el.activeModelLabel.textContent = state.model;
});

async function checkHealth() {
    try {
        const r = await fetch('/api/health');
        el.statusText.textContent = r.ok ? 'Online' : 'Offline';
    } catch { el.statusText.textContent = 'Offline'; }
}

document.addEventListener('DOMContentLoaded', async () => {
    document.getElementById('version-text').textContent = 'v' + document.body.dataset.version;
    document.getElementById('new-chat').addEventListener('click', () => newChat());
    document.getElementById('export-chat').addEventListener('click', exportChat);
    el.emptyState.querySelectorAll('.chip').forEach((c) => c.addEventListener('click', () => usePrompt(c.dataset.prompt)));
    showUser();
    await loadModels();
    loadConversations();
    await checkHealth();
    setInterval(checkHealth, 30000);
    el.messageInput.focus();
});
