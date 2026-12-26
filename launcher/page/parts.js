// =============================================================================
// FILE: launcher/page/parts.js
// PURPOSE:
//   What the screens are made of: the state they share, messages in passing,
//   dialogs, and the pieces that look the same everywhere. A text is always
//   set as text (h in dom.js), so a name or a message can contain anything.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, icon */
/* exported state, views, fill, head, chip, action, empty, problem, meter, facts, setting, versionLabel, timeAgo, gigabytes, reason, ask, askFirst, copyButton */

/** What more than one screen needs to know. */
const state = {
    viewLevel: 'simple', // view-level.js
    currentView: '',
    version: '',
    platform: '',        // win32, darwin or linux
    messages: [],        // the chat
    talk: null,          // which one it is (saved-chats.js)
    listHidden: false,   // the list of saved chats
    selectedModel: '',   // '' until chat-view.js picks one: 'node:<file>', 'org:<model>' or 'coordinator' (its agents)
    temperature: null,   // null: the model's own setting
    thinks: {},          // model -> true or false, where the person chose
    isLoading: false,
    chatStreamId: null,
};

/** A screen's name and the function that makes it. Each file adds its own. */
const views = {};

/** Puts something else into an element. As with h(), what is null, false or empty is left out. */
const fill = (el, ...inside) => el.replaceChildren(...inside.flat(Infinity).filter((x) => ![null, undefined, false, ''].includes(x)));

// ─── Pieces ──────────────────────────────────────────────────────────────────

/** The head of a screen: its title, a sentence, and what can be done there. */
const head = (title, about, ...actions) => h('header', { class: 'head' },
    h('div', {}, h('h2', { tabindex: '-1' }, title), about && h('p', {}, about)),
    actions.length > 0 && h('div', { class: 'buttons' }, actions));

const chip = (text, kind = '') => h('span', { class: `chip ${kind}` }, text);

/** A button. It can't be pressed again until what it does has ended. */
function action(text, does, kind = '', props = {}) {
    const b = h('button', { type: 'button', class: `btn ${kind}`, ...props, click: async () => {
        b.disabled = true;
        try { await does(b); } catch (e) { showToast(e.message || String(e), 'error'); } finally { b.disabled = false; }
    } }, text);
    return b;
}

const empty = (picture, title, text, ...actions) => h('div', { class: 'empty' }, icon(picture),
    h('h3', {}, title), text && h('p', {}, text), actions.length > 0 && h('div', { class: 'buttons' }, actions));

/** Why something can't be shown now, and the way to try again. */
const problem = (title, text, again) => empty('alert', title, text, again && action('Try again', again));

function meter(percent, label) {
    const value = Math.max(0, Math.min(100, Math.round(percent)));
    const fill = h('span', {});
    fill.style.width = `${value}%`;
    return h('div', { class: 'meter', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(value), 'aria-label': label }, fill);
}

/** [name, value] pairs; one without a value is left out. */
const facts = (pairs) => h('dl', { class: 'facts' }, pairs.filter(([, v]) => v !== '' && v !== null && v !== undefined)
    .map(([name, value]) => [h('dt', {}, name), h('dd', {}, value)]));

/** A line of settings: what it is on the left, the control on the right. */
const setting = (name, about, ...control) => h('div', { class: 'row' },
    h('div', { class: 'row-what' }, h('strong', {}, name), about && h('p', {}, about)), control);

/** Copies a text, and says so on the button. */
const copyButton = (text, props = {}) => action('Copy', async (b) => {
    try { await navigator.clipboard.writeText(typeof text === 'function' ? text() : text); } catch (e) { showToast(`Not copied: ${e.message}`, 'error'); return; }
    b.textContent = 'Copied';
    setTimeout(() => { b.textContent = 'Copy'; }, 1500);
}, '', props);

// ─── Words ───────────────────────────────────────────────────────────────────

/** "1.2.0" as "v1.2.0"; a build from the source ("f2d74f2", "dev") as it is. */
const versionLabel = (v) => { const s = String(v || '').trim(); return !s ? '?' : /^\d+\.\d+/.test(s) ? `v${s}` : s; };

function timeAgo(time) {
    const seconds = Math.round((Date.now() - new Date(time).getTime()) / 1000);
    if (!time || !Number.isFinite(seconds)) return 'never';
    const words = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });
    for (const [unit, size] of [['day', 86400], ['hour', 3600], ['minute', 60]]) {
        if (seconds >= size) return words.format(-Math.floor(seconds / size), unit);
    }
    return seconds < 10 ? 'just now' : words.format(-seconds, 'second');
}

/** An amount of memory given in MiB. */
const gigabytes = (mib) => { const n = Number(mib) || 0; return n < 1024 ? `${Math.round(n)} MB` : `${(n / 1024).toFixed(n >= 102400 ? 0 : 1)} GB`; };

/** Why a request failed, from any of the answers that the main process gives. */
const reason = (r) => (r && (r.error || (r.data && r.data.error && (r.data.error.message || r.data.error)))) || 'no answer';

/** A request to the main process. It never throws: a failure is an answer. */
async function ask(name, ...args) {
    try { return (await window.api[name](...args)) || { success: false, error: 'no answer' }; } catch (e) { return { success: false, error: e.message || String(e) }; }
}

// ─── Messages in passing, and dialogs ────────────────────────────────────────

const toasts = h('div', { class: 'toasts', role: 'status' });
document.body.append(toasts);

/** type: info, success, warning or error. does: [name, function], a button in the message; close: a word that only closes it. */
function showToast(text, type = 'info', ms = 5000, does = null, close = '') {
    const press = (word, then) => h('button', { type: 'button', class: 'btn btn-sm', click: () => { toast.remove(); then(); } }, word);
    const toast = h('div', { class: `toast ${type}` }, h('span', {}, text), does && press(...does), close && press(close, () => {}));
    toasts.append(toast);
    setTimeout(() => toast.remove(), ms);
}

let dialog = null; // { veil, ended, before }

/**
 * Shows something over the page. Escape and a click beside it close it, and
 * the keyboard stays inside it. closed() runs once, however it ends.
 */
function openDialog(content, { closed = () => {}, className = '', top = false, label } = {}) {
    closeDialog();
    const box = h('div', { class: `dialog ${className}`, role: 'dialog', 'aria-modal': 'true', 'aria-label': label, tabindex: '-1' }, content);
    const veil = h('div', { class: `veil ${top ? 'top' : ''}`,
        click: (e) => { if (e.target === veil) closeDialog(); },
        keydown: (e) => { if (e.key === 'Escape') { e.stopPropagation(); closeDialog(); } } }, box);
    dialog = { veil, closed, before: document.activeElement };
    document.getElementById('app').inert = true;
    document.body.append(veil);
    (box.querySelector('[autofocus]') || box).focus();
    return box;
}

function closeDialog() {
    if (!dialog) return;
    const { veil, closed, before } = dialog;
    dialog = null;
    veil.remove();
    document.getElementById('app').inert = false;
    if (before && before.isConnected) before.focus();
    closed();
}

/** Asks before something that can't be taken back: a promise of true or false. */
const askFirst = (title, text, yes, kind = 'btn-primary') => new Promise((resolve) => {
    let answer = false;
    openDialog([h('h2', {}, title), h('p', {}, text), h('div', { class: 'buttons' },
        h('button', { type: 'button', class: `btn ${kind}`, click: () => { answer = true; closeDialog(); } }, yes),
        h('button', { type: 'button', class: 'btn', autofocus: '', click: closeDialog }, 'Cancel'))], { closed: () => resolve(answer), label: title });
});
