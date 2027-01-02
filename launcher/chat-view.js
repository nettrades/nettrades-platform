// =============================================================================
// FILE: launcher/chat-view.js
// PURPOSE:
//   The AI Chat screen: which model answers, the messages, and the message
//   box. index.html loads it after page/, whose state, views and showToast it
//   uses; the page opens it as views.chat. The functions that decide what
//   is sent and what is said about an answer don't touch the page, and the
//   tests load them through module.exports.
//
//   A message is { role, content, at, time }, and an answer also has:
//     writing    true while it is being written
//     waiting    what is shown until its first word
//     reasoning  what a reasoning model thought before it answered
//     steps      what it looked at in the person's folders (agent-view.js)
//     by         who wrote it: { model }, its name, on this computer;
//                { model, where } through the Coordinator, where is as its
//                inference API says it; { track, intent } or
//                { agents: true } of its agents
//     speed      { tokens, perSecond }, from the model on this computer
//     note       a line under it: stopped, cut off, failed
//   A question can have files (page/chat-attachments.js), named in its note.
//   A model on this computer gets their text behind the question.
//     isError    true when the content is an error message, not an answer
//   What the organisation answers, page/organisation-chats.js asks.
//
//   Each message is drawn once and then brought up to date, never drawn
//   again as a whole. So what is finished stays in place while the next
//   answer is written: a selection in it survives, and the message box keeps
//   what a person is already typing.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global state, views, showToast, switchTab, Markdown, modelStore, SavedChats, NewChat, ChatAttachments, ChatFiles, ChatCode, ChatOrganisation, OrganisationChats, Documents, Programs, Presets, AgentView */
(function (root) {
    'use strict';

    const { endText } = root.AgentView || require('./agent-view');

    // ─── What is sent, and what is said about an answer ──────────────────────

    /** What a person said, with the text of its files behind it. Pictures come after that; for a model that can't see, their names are left. */
    function withFiles({ content, files = [] }, sees) {
        const pictures = files.filter((f) => f.dataUrl);
        const text = [content, ...files.filter((f) => f.text).map((f) => `File: ${f.name}\n${f.text}`), ...(sees ? [] : pictures.map((f) => `(a picture: ${f.name})`))].filter(Boolean).join('\n\n');
        return sees && pictures.length ? [...(text ? [{ type: 'text', text }] : []), ...pictures.map((f) => ({ type: 'image_url', image_url: { url: f.dataUrl } }))] : text;
    }
    const inParts = (content) => (typeof content === 'string' ? [{ type: 'text', text: content }] : content);
    const joined = (a, b) => (typeof a === 'string' && typeof b === 'string' ? `${a}\n\n${b}` : [...inParts(a), ...inParts(b)]);

    /**
     * The conversation as a model takes it: what was said, without error
     * messages. A question that got no answer is joined with the next one,
     * because many models refuse two messages in a row from the same side.
     * sees: the model can look at pictures (#933).
     */
    function toSend(messages, sees = false) {
        const out = [];
        for (const m of messages) {
            const content = withFiles(m, sees);
            if (m.isError || !content || (m.role !== 'user' && m.role !== 'assistant')) continue;
            const last = out[out.length - 1];
            if (last && last.role === m.role) last.content = joined(last.content, content);
            else out.push({ role: m.role, content });
        }
        return out;
    }

    /** Ends an answer: r is what nodeChatStream or coordinatorChatStream returned. */
    function finish(msg, r, who = 'The model on this computer') {
        msg.writing = false;
        msg.waiting = '';
        // The main process has the whole answer, with what came last.
        if (typeof r.content === 'string' && r.content.length >= msg.content.length) msg.content = r.content;
        if (typeof r.reasoning === 'string' && r.reasoning.length >= msg.reasoning.length) msg.reasoning = r.reasoning;
        if (r.speed) msg.speed = r.speed;
        const why = r.error || (r.status ? `HTTP ${r.status}` : 'no answer');
        const full = r.finishReason === 'length';
        if (r.stopped) msg.note = 'Stopped';
        else if (r.success && msg.content) {
            if (endText(r.finishReason)) msg.note = endText(r.finishReason);
            else if (full) msg.note = 'The answer is cut off here: this chat is as long as the model can follow. Start a new chat to go on.';
        } else if (r.success) {
            msg.note = endText(r.finishReason) || (full && msg.reasoning
                ? 'The model used all its room thinking and did not answer. Try again, or ask something shorter.'
                : 'The model gave no answer.');
        } else if (msg.content) msg.note = `❌ The answer stopped: ${why}`;
        else if (/exceeds the available context size/i.test(why)) {
            // As llama-server says it, with numbers that help nobody.
            msg.content = '❌ This is more than the model can hold at once. Ask with fewer or shorter files, or start a new chat. In Models you can also give this model more room.';
            msg.isError = true;
        }
        else {
            msg.content = `❌ ${who} did not answer: ${why}`;
            msg.isError = true;
        }
        return msg;
    }

    /** Whether a key press sends the message: Enter does, a new line is Shift+Enter. */
    function sends(e) {
        // While Chinese, Japanese or Korean text is being composed, Enter
        // chooses a word (229 is what some systems report for it).
        return e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey && !e.isComposing && e.keyCode !== 229;
    }

    /** What the person should know about where their words go. */
    function whereText(chosen, organisation = false) {
        const check = 'A model can be wrong: check what matters.';
        if (chosen.startsWith('node:') && organisation) return `🔒 Answered on this computer. What the model looks up goes to your organisation's Coordinator. ${check}`;
        if (chosen.startsWith('node:')) return `🔒 Answered on this computer. What you write stays here. ${check}`;
        if (chosen === 'coordinator' || chosen.startsWith('org:')) return `🏢 Answered by your organisation's Coordinator. What you write goes there. ${check}`;
        return '';
    }

    /** Who wrote an answer, and where. */
    function byText(by) {
        if (by.agents) return 'Written by the agents of your organisation';
        if (by.intent) return `Coordinator, track: ${by.track}, intent: ${by.intent}`;
        const where = { own_computers: 'on your organisation\'s computers', registered_engine: 'in a data centre that your administrator added' }[by.where];
        return by.where ? `Written by ${by.model || 'a model'} ${where || 'through your Coordinator'}` : `Written on this computer by ${by.model}`;
    }

    /**
     * The organisation's models in the menu, as [value, text]: first the one
     * that answers when nobody chooses. org is what coordinatorModels returned.
     */
    function organisationsModels(org) {
        if (!org.success) return [];
        const label = (id) => (id === 'auto' ? 'Automatic' : id);
        const others = org.models.filter((id) => id !== org.standard).map((id) => [`org:${id}`, `🏢 ${label(id)}`]);
        return org.standard ? [['org:', `🏢 ${label(org.standard)} (your organisation's default)`], ...others] : others;
    }

    /**
     * The model that is chosen in the menu: still the same one, else the one
     * that is loaded here, else the first. A chat with a model on this
     * computer never moves to the organisation by itself: '' then, and the
     * person chooses.
     */
    function choice(values, selected, loaded) {
        if (values.includes(selected)) return selected;
        const here = values.filter((v) => v.startsWith('node:'));
        if (here.length) return here.includes(`node:${loaded}`) ? `node:${loaded}` : here[0];
        return selected.startsWith('node:') ? '' : values[0] || '';
    }

    const api = { toSend, finish, sends, whereText, byText, organisationsModels, choice };
    root.ChatView = api;
    if (typeof module !== 'undefined' && module.exports) { module.exports = api; return; }

    // ─── The screen ──────────────────────────────────────────────────────────

    let ui = null;       // the parts of the screen that is open
    let given = '';      // the model that the page chose; null: the person did
    let draft = '';      // what is in the message box, kept when the tab changes
    let editing = null;  // the message being changed: its place in state.messages
    const drawn = new WeakMap(); // message -> its elements

    const now = () => { const at = new Date(); return { at: at.toISOString(), time: at.toLocaleTimeString() }; };
    const isLocal = () => state.selectedModel.startsWith('node:');
    // The name of a model in our catalogue; of any other, its file.
    const nameOf = (m) => m.name || m.id.replace(/\.gguf$/i, '');

    function make(tag, className, text) {
        const el = document.createElement(tag);
        if (className) el.className = className;
        if (text) el.textContent = text;
        return el;
    }

    function button(text, className, title, onClick) {
        const b = make('button', className, text);
        b.type = 'button';
        if (title) b.title = title;
        b.addEventListener('click', () => onClick(b));
        return b;
    }

    const SLOW_MS = 4000;
    const setText = (el, text) => { if (el.textContent !== text) el.textContent = text; };

    views.chat = function () {
        const container = make('div', 'chat-container');
        ui = {
            select: make('select'), clear: button('New chat', 'btn btn-secondary', 'Start again with an empty chat. This one stays in the list', fresh),
            list: make('div', 'chat-messages'), editing: make('div', 'chat-editing'), input: make('textarea'),
            workspace: OrganisationChats.control(anotherWorkspace),
            send: button('Send', '', '', send), stop: button('Stop', '', '', stop), where: make('div', 'chat-where'),
            presets: Presets.control(() => state.talk, isLocal), think: thinkFirst(), files: ChatFiles.control(() => chosen().tools), documents: Documents.control(() => chosen().tools), code: ChatCode.control(() => chosen().tools), programs: Programs.control(() => chosen().tools), organisation: ChatOrganisation.control(() => chosen().tools, () => draw()),
        };
        ui.select.id = 'chat-model';
        ui.select.append(new Option('Loading models…', ''));
        ui.select.addEventListener('change', () => { state.selectedModel = ui.select.value; picked(); drawThinking(); drawTools(); draw(); });
        const model = make('label', '', 'Model: ');
        model.append(ui.select);
        const controls = make('div', 'chat-controls');
        controls.append(model, ui.workspace.el, ui.presets.el, ui.think, ui.files.el, ui.documents.el, ui.code.el, ui.programs.el, ui.organisation.el, temperature(), ui.clear);

        // Screen readers read an answer once it is finished, not at each word.
        ui.list.id = 'chat-messages';
        ui.list.setAttribute('role', 'log');
        ui.list.setAttribute('aria-label', 'Messages');

        ui.editing.append(make('span', '', 'You are changing an earlier message. What came after it is replaced when you send.'),
            button('Cancel', 'btn-plain', '', () => { editing = null; setDraft('', []); draw(); }));

        ui.input.id = 'chat-input';
        ui.input.rows = 1;
        ui.input.spellcheck = true; // the Launcher's page checks only what says so
        ui.input.placeholder = 'Type your message. Shift+Enter starts a new line.';
        ui.input.setAttribute('aria-label', 'Your message');
        ui.input.value = draft;
        ui.input.addEventListener('input', () => { draft = ui.input.value; });
        ui.input.addEventListener('keydown', (e) => { if (sends(e)) { e.preventDefault(); send(); } });
        ui.send.id = 'chat-send';
        ui.stop.id = 'chat-stop';
        const box = make('div', 'chat-input-container');
        const talk = make('div', 'chat-talk');
        ui.attached = ChatAttachments.control(() => (isLocal() ? ChatAttachments.here(chosen()) : OrganisationChats.takesFiles() ? ChatAttachments.PLACES.organisation : null), ui.input, talk);
        box.append(ui.attached.pick, ui.attached.button, ui.input, ui.send, ui.stop);

        if (!state.talk) state.talk = SavedChats.newTalk();
        const notice = make('div', 'chat-unsaved', 'This chat isn\'t saved on this computer. It is gone when you open another one or close the Launcher.');
        const given = { talk: () => state.talk, show, fresh, notice };
        const saved = OrganisationChats.panel(given, SavedChats.panel(given));
        const lists = button('☰ Chats', 'btn btn-secondary', 'Show or hide the saved chats', () => showList(saved.hidden));
        const showList = (open) => {
            saved.hidden = !open;
            lists.setAttribute('aria-expanded', String(open));
            state.listHidden = !open;
        };
        showList(!state.listHidden);
        controls.prepend(lists);
        talk.append(notice, ui.list, ui.editing, ui.attached.chips, box, ui.where);
        const both = make('div', 'chat-both');
        both.append(saved, talk);
        container.append(make('h2', 'unseen', 'Chat'), controls, both);
        draw({ toEnd: true });
        listModels();
        // Once the page has put the screen in place.
        setTimeout(() => { if (ui.input.isConnected) { draw({ toEnd: true }); ui.input.focus(); } }, 0);
        return container;
    };

    /** The person chose a model. Without a graphics card, that says where later chats begin. */
    function picked() {
        given = null;
        const here = isLocal();
        if (!state.chatModelList.processorOnly || here === !!state.chatModelList.newChatsHere) return;
        state.chatModelList.newChatsHere = here;
        window.api.newChatsHere(here).catch(() => {}); // then it counts until the Launcher is closed
    }
    /** Chat with this model: pressed on the Models screen. */
    api.choose = (value) => { state.selectedModel = value; given = null; };
    /** A new chat in which the person has neither written nor chosen anything. */
    const untouched = () => state.selectedModel === given && !state.messages.length && !draft && !state.talk.elsewhere && !state.talk.unsaved;

    /** The model on this computer that is chosen, as the list has it, or {}. */
    const chosen = () => ((state.chatModelList || {}).models || []).find((m) => `node:${m.id}` === state.selectedModel) || {};
    /** Whether it thinks before it answers: what the person chose, else what its maker did. */
    const thinks = (m) => state.thinks[m.id] ?? m.thinking === 'on';

    /** A model that can think first: better at hard questions, and slower. */
    function thinkFirst() {
        const label = make('label', '', 'Think first ');
        label.title = 'The model thinks before it answers. Better for hard questions, and slower.';
        const box = make('input');
        box.type = 'checkbox';
        box.id = 'chat-think';
        box.addEventListener('change', () => { state.thinks[chosen().id] = box.checked; });
        label.append(box);
        return label;
    }

    /**
     * How freely the model chooses its words. Many models carry the settings
     * their maker recommends, so nothing is sent unless the person chooses.
     */
    function temperature() {
        const part = make('span', 'chat-temperature advanced-only');
        const own = make('input');
        const slider = make('input');
        const value = make('span');
        const show = () => {
            own.checked = state.temperature === null;
            slider.disabled = own.checked;
            setText(value, own.checked ? '' : state.temperature.toFixed(1));
        };
        own.type = 'checkbox';
        own.id = 'chat-temp-own';
        own.addEventListener('change', () => { state.temperature = own.checked ? null : Number(slider.value); show(); });
        Object.assign(slider, { type: 'range', min: '0', max: '1', step: '0.1', id: 'chat-temp' });
        slider.value = String(state.temperature ?? 0.7);
        slider.setAttribute('aria-label', 'Temperature');
        slider.addEventListener('input', () => { state.temperature = Number(slider.value); show(); });
        const label = make('label', '', 'Temperature: the model\'s own ');
        label.append(own);
        part.append(label, slider, value);
        show();
        return part;
    }

    // ─── The models ──────────────────────────────────────────────────────────

    // The greeting depends on the models: one is being started for this chat
    // (chatWith in page/models.js), one is on its way, or one has arrived.
    const coming = () => (modelStore.open().find((x) => ['starting', 'running'].includes(modelStore.progressOf(x.filename).is)) || {}).name || '';
    let before = { now: '', files: '' };
    modelStore.watch((s) => {
        const next = { now: `${s.starting}|${coming()}`, files: (s.models || []).map((m) => `${m.id}${m.vision ? ' sees' : ''}`).join('|') };
        const last = before;
        before = next;
        if (!ui || !ui.list.isConnected) return;
        if (next.files !== last.files) listModels();
        else {
            if (next.now !== last.now) draw();
            ui.attached.draw(); // how far a file for pictures is
        }
    });
    /** Reads the list of models again, if the chat is open. */
    api.refresh = () => { if (ui && ui.list.isConnected) listModels(); };

    /** Draws the last known list at once, then asks the NODE for a new one. */
    async function listModels() {
        if (state.chatModelList) drawModels(state.chatModelList);
        const no = () => ({ success: false });
        const show = (more) => {
            state.chatModelList = { org: no(), ...state.chatModelList, ...more };
            drawModels(state.chatModelList);
            draw();
        };
        // The Coordinator's models and agents are offered to somebody who is
        // signed in, and where this Launcher has its key. This computer's own
        // don't wait for its answer.
        const organisation = window.api.coordinatorModels(state.talk.workspace || OrganisationChats.workspace()).catch(no);
        show(await window.api.nodeModelAdmission().catch(no));
        const org = await organisation;
        OrganisationChats.offered(org);
        show({ org });
    }

    function drawModels(r) {
        // One that the organisation doesn't allow would only answer with a refusal (#616).
        const local = r.success && Array.isArray(r.models) ? r.models.filter((m) => m.allowed !== false) : [];
        const options = local.map((m) => [`node:${m.id}`, `💻 ${nameOf(m)}${r.loaded === m.id ? ' (loaded)' : ''}${m.badge === 'red' ? ' (too large)' : ''}`]);
        options.push(...organisationsModels(r.org));
        if (r.org.success) options.push(['coordinator', '🤖 Agents of your organisation']);
        const values = options.map(([value]) => value);
        const before = state.selectedModel;
        // One that isn't saved stays on this computer, unless the person chose.
        const leave = state.talk.unsaved && before === given && !isLocal();
        state.selectedModel = NewChat.begins(values, r, untouched()) || choice(values, leave ? '' : before, r.loaded);
        if (state.selectedModel !== before) given = state.selectedModel;
        if (!state.selectedModel) options.unshift(['', options.length ? 'Choose a model' : 'No model yet']);
        const same = options.length === ui.select.options.length
            && options.every(([value, text], i) => ui.select.options[i].value === value && ui.select.options[i].textContent === text);
        if (!same) ui.select.replaceChildren(...options.map(([value, text]) => new Option(text, value)));
        ui.select.value = state.selectedModel;
        drawThinking();
        drawTools();
    }

    const drawTools = () => [ui.presets, ui.files, ui.documents, ui.code, ui.programs, ui.organisation, ui.workspace, ui.attached].forEach((x) => x.draw());

    function drawThinking() {
        const m = chosen();
        ui.think.hidden = !m.thinking;
        ui.think.firstElementChild.checked = thinks(m);
    }

    // ─── The messages ────────────────────────────────────────────────────────

    /**
     * Brings the screen up to date. The view follows the answer only while
     * the person is at the end, so scrolling up to read is not undone.
     */
    function draw({ toEnd = false } = {}) {
        if (!ui) return;
        const { list } = ui;
        const follow = toEnd || list.scrollHeight - list.scrollTop - list.clientHeight < 40;
        const els = state.messages.length ? state.messages.map(element) : [greeting()];
        els.forEach((el, i) => { if (list.children[i] !== el) list.insertBefore(el, list.children[i] || null); });
        while (list.children.length > els.length) list.lastElementChild.remove();
        list.setAttribute('aria-busy', String(state.isLoading));
        if (follow) list.scrollTop = list.scrollHeight;

        const stops = !!state.chatStreamId;
        ui.stop.style.display = stops ? '' : 'none';
        ui.send.style.display = stops ? 'none' : '';
        ui.send.disabled = state.isLoading || !state.selectedModel;
        ui.editing.style.display = editing === null ? 'none' : '';
        setText(ui.where, `${NewChat.why(state.selectedModel, state.chatModelList, untouched())} ${whereText(state.selectedModel, ui.organisation.on())}`.trim());
    }

    function greeting() {
        const el = make('div', 'welcome-message');
        const { starting, models } = modelStore.state;
        if (starting && state.selectedModel === `node:${starting}`) {
            el.append(make('h3', '', `Starting ${nameOf((models || []).find((m) => m.id === starting) || { id: starting })}…`),
                make('p', '', 'This can take a minute. You can write your question already.'));
        } else if (state.chatModelList && !state.selectedModel && coming()) {
            el.append(make('h3', '', `${coming()} is on its way`),
                make('p', '', 'You can chat as soon as it is here. Downloads shows how far it is.'));
        } else if (state.chatModelList && !state.selectedModel) {
            el.append(make('h3', '', 'There is no model on this computer yet'),
                make('p', '', 'A model is the program that answers you. Download one once, and it works without the internet.'),
                button('Choose a model', 'btn btn-primary', '', () => switchTab('models')));
        } else {
            el.append(make('h3', '', 'What would you like to know?'),
                make('p', '', 'Ask a question, paste a text to shorten or translate, or get help with a letter, a table or some code.'));
        }
        return el;
    }

    function element(msg, i) {
        let p = drawn.get(msg);
        if (!p) {
            p = { el: make('div', `message message-${msg.role}`), text: make('div', 'message-text'), note: make('div', 'message-note'), foot: make('div', 'message-foot') };
            p.foot.append(make('span', 'time', msg.time));
            if (msg.role === 'user') p.edit = button('Edit', 'message-action', 'Change this message and ask again', () => edit(msg));
            else {
                p.by = make('span', 'message-by');
                p.speed = make('span', 'message-speed advanced-only');
                p.copy = button('Copy', 'message-action message-copy', 'Copy the whole answer', (b) => copyAnswer(msg.content, b));
                p.again = button('Try again', 'message-action message-again', 'Ask for another answer', tryAgain);
            }
            p.foot.append(...[p.by, p.speed, p.edit, p.copy, p.again].filter(Boolean));
            p.el.append(p.text, p.note, p.foot);
            drawn.set(msg, p);
        }
        // An answer has formatting (markdown.js). The person's own words and
        // error messages are shown exactly as they are.
        if (p.content !== msg.content) {
            p.content = msg.content;
            p.formatted = msg.role === 'assistant' && !msg.isError;
            p.text.classList.toggle('md', p.formatted);
            if (p.formatted) Markdown.show(p.text, msg.content, { onCopy: copyText });
            else p.text.textContent = msg.content;
        }
        p.el.classList.toggle('message-error', !!msg.isError);
        p.el.classList.toggle('message-waiting', !!msg.writing && !msg.content);
        setText(p.note, msg.writing && !msg.content && !msg.reasoning && !msg.steps ? msg.waiting : msg.note || '');
        if (msg.reasoning) thinking(p, msg);
        if (msg.steps) ChatFiles.steps(p, msg.steps);
        if (msg.sources && !msg.writing) Documents.sources(p, msg.sources);
        if (msg.by) setText(p.by, byText(msg.by));
        if (msg.speed) setText(p.speed, `${msg.speed.tokens} tokens, ${msg.speed.perSecond.toFixed(1)} per second`);
        // What can be done with a message.
        const show = (b, yes) => { if (b) b.style.display = yes ? '' : 'none'; };
        show(p.copy, !msg.writing && !msg.isError && msg.content);
        show(p.edit, !state.isLoading);
        show(p.again, !state.isLoading && i === state.messages.length - 1);
        return p.el;
    }

    /** What a reasoning model thinks: open while it thinks, folded once it answers. */
    function thinking(p, msg) {
        if (!p.thought) {
            p.thinking = make('details', 'message-thinking');
            p.thinking.open = true;
            p.thought = make('div', 'message-thinking-text');
            p.thinking.append(make('summary', '', 'Thinking'), p.thought);
            p.el.prepend(p.thinking);
        }
        if (!p.folded && (msg.content || !msg.writing)) { p.folded = true; p.thinking.open = false; }
        setText(p.thought, msg.reasoning);
    }

    // ─── Copy ────────────────────────────────────────────────────────────────

    /** Says on a Copy button that the copy was made, for a moment. */
    async function copied(done, b) {
        try { await done; } catch (e) { showToast(`❌ Not copied: ${e.message}`, 'error'); return; }
        b.textContent = 'Copied';
        setTimeout(() => { b.textContent = 'Copy'; }, 1500);
    }

    const copyText = (text, b) => copied(navigator.clipboard.writeText(text), b);

    /**
     * A whole answer is copied in two forms, and the program it is pasted
     * into takes the one it can use: as the model wrote it, for a text
     * editor, and with its formatting, for a document or an e-mail.
     */
    function copyAnswer(text, b) {
        const page = make('div');
        Markdown.show(page, text);
        for (const head of page.querySelectorAll('.md-code-head')) head.remove();
        for (const table of page.querySelectorAll('table')) table.setAttribute('border', '1');
        return copied(navigator.clipboard.write([new ClipboardItem({
            'text/plain': new Blob([text], { type: 'text/plain' }),
            'text/html': new Blob([page.innerHTML], { type: 'text/html' }),
        })]), b);
    }

    // ─── What a person can do ────────────────────────────────────────────────

    function setDraft(text, files) {
        draft = text;
        ui.input.value = text;
        ui.attached.set(files);
    }

    async function send() {
        const content = draft.trim();
        const files = ui.attached.ready(); // null while one is being read, or when this model takes none
        if (!files || !(content || files.length) || state.isLoading || !state.selectedModel) return;
        const earlier = editing === null ? state.messages : state.messages.slice(0, editing);
        if (!await OrganisationChats.settle(earlier, state.talk, isLocal(), become)) return;
        if (editing !== null) { cut(editing); editing = null; }
        state.messages.push({ role: 'user', content, ...now(), ...(files.length && { files, note: ChatAttachments.line(files) }) });
        setDraft('', []);
        await answer();
    }

    /** Takes away the messages from a place on. */
    function cut(place) {
        state.messages.length = place;
        state.talk.saved = Math.min(state.talk.saved, place);
    }

    /** Asks for the last answer again, from the model that is chosen now. */
    async function tryAgain() {
        if (state.isLoading || !await OrganisationChats.settle(state.messages, state.talk, isLocal(), become)) return;
        while (state.messages.length && state.messages[state.messages.length - 1].role === 'assistant') cut(state.messages.length - 1);
        if (state.messages.length) await answer();
    }

    async function edit(msg) {
        const files = await OrganisationChats.filesOf(msg, state.talk);
        if (state.isLoading || !files || !state.messages.includes(msg)) return;
        editing = state.messages.indexOf(msg);
        setDraft(msg.content, files);
        draw();
        ui.input.focus();
    }

    /** Ends the answer being written. The text so far stays. */
    async function stop() {
        ui.stop.disabled = true;
        try { await window.api.chatStop(state.chatStreamId); } catch (_) { /* the answer may already have ended */ }
        ui.stop.disabled = false;
    }

    /** Shows another chat. One that is still being answered ends first, and is saved. */
    function show(messages, talk) {
        if (state.chatStreamId) stop();
        state.messages = messages;
        state.talk = talk;
        state.threadId = null; // a new conversation for the Coordinator too
        editing = null;
        if (messages.length && state.chatModelList) {
            // It goes on where it is, unless the person chooses otherwise.
            const { org, loaded } = state.chatModelList;
            if (talk.elsewhere && isLocal() && org.success) state.selectedModel = talk.agents ? 'coordinator' : 'org:';
            else if (!talk.elsewhere && !isLocal()) state.selectedModel = given = choice([...ui.select.options].map((o) => o.value), '', loaded) || state.selectedModel;
            drawModels(state.chatModelList);
        } else if (state.chatModelList) drawModels(state.chatModelList); // a new chat
        OrganisationChats.opened(talk);
        ui.presets.draw();
        draw({ toEnd: true });
        ui.input.focus();
    }

    /** The chat goes on as this copy, at another place (page/organisation-chats.js). */
    function become(messages, talk) {
        state.messages = messages;
        state.talk = talk;
        state.threadId = null;
        SavedChats.draw();
    }

    /** Another workspace has models of its own, and a chat stays in the one it was begun in. */
    function anotherWorkspace() {
        if (state.talk.conversation) fresh();
        listModels();
    }

    function fresh() {
        show([], SavedChats.newTalk());
        SavedChats.draw();
    }

    // ─── An answer ───────────────────────────────────────────────────────────

    async function answer() {
        const { messages: all, talk } = state; // they stay these, whatever is opened meanwhile
        const messages = toSend(all, isLocal() && !!chosen().vision);
        const msg = { role: 'assistant', content: '', reasoning: '', ...now(), writing: true, waiting: '' };
        all.push(msg);
        if (!isLocal()) talk.elsewhere = true;
        SavedChats.save(talk, all); // the question, before the answer is there
        state.isLoading = true;
        try {
            if (isLocal()) await fromThisComputer(msg, messages);
            else await OrganisationChats.answer(msg, all.slice(0, -1), talk, { asWritten, finish, toSend, draw });
        } catch (e) {
            finish(msg, { success: false, error: e.message || String(e) }, isLocal() ? undefined : 'The Coordinator');
        }
        state.chatStreamId = null;
        state.isLoading = false;
        SavedChats.save(talk, all);
        draw();
        listModels(); // the model that answered is loaded now
    }

    /**
     * The model on this computer, through the NODE daemon and behind the
     * Launcher's memory check: the answer appears as it is written.
     */
    async function fromThisComputer(msg, messages) {
        const model = state.selectedModel.slice('node:'.length);
        const list = state.chatModelList || {};
        const name = nameOf((list.models || []).find((m) => m.id === model) || { id: model });
        msg.by = { model: name };
        msg.waiting = list.loaded === model ? 'Reading your message…' : `Starting ${name}. The first answer can take a minute…`;
        // The driver of a graphics card prepares itself for each new model,
        // up to half a minute in all, and keeps that for the next time.
        const slow = list.loaded === model && setTimeout(() => { msg.waiting = 'Getting ready. The first answers of a new model take longer, only once…'; draw(); }, SLOW_MS);
        const body = { model, messages: Presets.withInstructions(messages, state.talk.instructions) };
        if (state.temperature !== null) body.temperature = state.temperature;
        if (ui.files.on()) body.files = true;
        if (ui.documents.on()) body.documents = true;
        if (ui.code.on()) body.code = true;
        if (ui.organisation.on()) body.organisation = true;
        if (ui.programs.on().length) body.programs = ui.programs.on();
        if (model in state.thinks) body.chat_template_kwargs = { enable_thinking: state.thinks[model] };
        try { finish(msg, await asWritten(msg, (id) => window.api.nodeChatStream(id, body))); } finally { clearTimeout(slow); }
        const found = AgentView.sourcesIn(msg.content, msg.steps);
        if (found.sources.length) msg.sources = found;
    }

    /** Shows an answer as it is written, and gives the whole of it: what ask(id) returns. */
    async function asWritten(msg, ask) {
        const id = crypto.randomUUID();
        state.chatStreamId = id;
        draw({ toEnd: true });
        const off = window.api.onChatText((d) => {
            if (!d || d.id !== id) return;
            if (typeof d.reasoning === 'string') msg.reasoning += d.reasoning;
            if (typeof d.text === 'string') msg.content += d.text;
            if (d.step) (msg.steps ||= []).push(d.step);
            draw();
        });
        try { return await ask(id) || {}; } finally { off(); }
    }
})(typeof window !== 'undefined' ? window : globalThis);
