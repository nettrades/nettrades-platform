// =============================================================================
// FILE: launcher/page/shell.js
// PURPOSE:
//   The frame of the Launcher: which screens there are, the menu, and going
//   from one to another. A screen with several parts has them as tabs, and
//   switchTab() takes the name of a part, so a link can lead to any of them.
//
//   Simple and Advanced (view-level.js): Simple has fewer entries in the menu
//   and hides what has the class advanced-only. It turns nothing off, and a
//   link to another screen still opens it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, icon, state, views, ViewLevel, showToast, ask, openFinder, versionLabel */
/* exported SCREENS, PLACES, switchTab, toggleViewLevel, setViewLevel, menuNote */

const one = (id, name, picture, about) => ({ id, name, icon: picture, parts: [{ id, name, about }] });

/**
 * The menu. about: other words that a person may look for (page/finder.js).
 * The parts of a screen are its tabs.
 */
const SCREENS = [
    one('home', 'Home', 'home', 'start status mode sovereign hybrid cloud'),
    one('chat', 'Chat', 'chat', 'ask question answer conversation'),
    one('models', 'Models', 'models', 'download language model gguf hugging face search'),
    one('connect', 'Connect apps', 'plug', 'api key address base url openai anthropic editor formats'),
    { id: 'library', name: 'Library', icon: 'library', parts: [
        { id: 'deploy', name: 'NETTRADES', about: 'deploy install coordinator modules update upgrade repair sovereign ai in a box website' },
        { id: 'containers', name: 'Services', about: 'containers docker restart log health' },
        { id: 'backup', name: 'Backups', about: 'restore save' },
        { id: 'vpn', name: 'Private network', about: 'vpn wireguard peer' },
    ] },
    { id: 'computers', name: 'Computers', icon: 'computers', parts: [
        { id: 'nodes', name: 'Computers', about: 'nodes gpu graphics card worker' },
        { id: 'cluster', name: 'Cluster', about: 'rpc layers large model several computers' },
        { id: 'tokens', name: 'Add a computer', about: 'enrolment token join worker' },
        { id: 'routing', name: 'Where answers come from', about: 'routing router failover track' },
    ] },
    { id: 'organisation', name: 'Organisation', icon: 'organisation', parts: [
        { id: 'org-models', name: 'Models and mode', about: 'which model answers operational mode' },
        { id: 'org-store', name: 'Models on the server', about: 'download model gguf catalogue delete disk coordinator' },
        { id: 'org-training', name: 'Train a model', about: 'training fine-tuning lora examples adapter learn coordinator' },
        { id: 'org-workflows', name: 'Workflows', about: 'steps automation automate agent studio langgraph builder picture' },
        { id: 'org-network', name: 'Private network', about: 'wireguard vpn peer device tunnel internet coordinator' },
        { id: 'org-people', name: 'People', about: 'invite roles accounts workspaces experts' },
        { id: 'org-keys', name: 'API keys', about: 'application keys machines' },
        { id: 'org-connections', name: 'Connections', about: 'business systems erp crm e-mail mail server smtp notifications' },
        { id: 'org-conversations', name: 'Conversations', about: 'retention keep delete chats hold legal policy' },
        { id: 'org-nodes', name: 'Rules for computers', about: 'nodes own models allowed fixed list source catalogue formats policy' },
        { id: 'org-usage', name: 'Usage and fairness', about: 'statistics bias tokens' },
        { id: 'org-backups', name: 'Backups', about: 'coordinator backup restore restic s3 second place recovery' },
        { id: 'org-updates', name: 'Updates', about: 'coordinator version major patch upgrade approve hours' },
        { id: 'org-diagnosis', name: 'Diagnosis', about: 'problem error broken not working check health status troubleshooting why' },
        { id: 'org-settings', name: 'Settings', about: 'first page coordinator settings' },
    ] },
    { ...one('downloads', 'Downloads', 'download', 'progress updates installation'), end: true },
    { id: 'settings-all', name: 'Settings', icon: 'settings', end: true, parts: [
        { id: 'settings', name: 'General', about: 'theme light dark simple advanced start with the computer welcome' },
        { id: 'updates', name: 'Updates', about: 'version restart night hours patch upgrade' },
        { id: 'model-settings', name: 'Models', about: 'download site modelscope hugging face search memory check' },
        { id: 'privacy', name: 'Privacy', about: 'operational mode sovereign selling capacity folders files assistant' },
        { id: 'documents', name: 'Documents', about: 'knowledge base word markdown text sources assistant add remove' },
        { id: 'programs', name: 'Programs with tools', about: 'mcp server tools assistant calendar database add approve' },
        { id: 'connection', name: 'Coordinator address', about: 'server url proxy langgraph dynamo' },
        { id: 'about', name: 'About', about: 'version licence website' },
    ] },
];
/** Every place to go: { id, name, about, screen }. */
const PLACES = SCREENS.flatMap((screen) => screen.parts.map((part) => ({ ...part, screen })));
const placeOf = (id) => PLACES.find((p) => p.id === id) || PLACES[0];

const items = new Map(); // screen id -> its entry in the menu: { el, count, extra }
const lastPart = new Map(); // screen id -> the part that was open last
const content = h('main', { class: 'content', id: 'content' });

function entry(screen) {
    const count = h('span', { class: 'nav-count' });
    const extra = h('span', {});
    const el = h('button', { type: 'button', class: 'nav-item', 'data-tab': screen.id, title: screen.name,
        click: () => switchTab(lastPart.get(screen.id) || screen.parts[0].id) },
    icon(screen.icon), h('span', { class: 'nav-name' }, screen.name), count, extra);
    items.set(screen.id, { el, count, extra });
    return el;
}

/** A word beside an entry of the menu, and something below it, such as a progress bar. */
function menuNote(id, text, extra = null) {
    const { count, extra: place } = items.get(id);
    if (count.textContent !== text) count.textContent = text;
    fill(place, ...(extra ? [extra] : []));
}

const level = h('button', { type: 'button', class: 'link level', id: 'view-level-toggle', click: () => toggleViewLevel() });

function drawFrame() {
    document.getElementById('app').append(
        h('nav', { class: 'side', 'aria-label': 'Screens' },
            h('div', { class: 'brand' }, h('img', { class: 'mark', src: 'mark.svg', alt: '' }), h('span', {}, 'NETTRADES')),
            h('button', { type: 'button', class: 'find', title: 'Find a screen or a setting', click: () => openFinder() }, icon('search'), h('span', {}, 'Find'), h('kbd', {}, state.platform === 'darwin' ? '⌘ K' : 'Ctrl K')),
            h('div', { class: 'nav' }, SCREENS.filter((s) => !s.end).map(entry)),
            h('div', { class: 'nav end' }, SCREENS.filter((s) => s.end).map(entry), level)),
        content);
}

/** Opens a part of a screen. */
function switchTab(id) {
    const place = placeOf(id);
    const { screen } = place;
    const before = placeOf(state.currentView).screen;
    state.currentView = place.id;
    lastPart.set(screen.id, place.id);
    for (const [name, { el }] of items) {
        el.classList.toggle('active', name === screen.id);
        if (name === screen.id) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current');
    }
    const part = h('section', { id: `tab-${place.id}`, class: 'tab-content active', ...(screen.parts.length > 1 && { role: 'tabpanel', 'aria-label': place.name }) }, views[place.id]());
    const tabs = screen.parts.length > 1 && h('div', { class: 'tabs', role: 'tablist', 'aria-label': screen.name, keydown: moveInTabs },
        screen.parts.map((p) => h('button', { type: 'button', role: 'tab', 'data-part': p.id, 'aria-selected': String(p.id === place.id),
            tabindex: p.id === place.id ? '0' : '-1', click: () => { switchTab(p.id); content.querySelector('[aria-selected="true"]').focus(); } }, p.name)));
    fill(content, h('div', { class: `screen${place.id === 'chat' ? ' full' : ''}` }, tabs, part));
    if (before !== screen) content.scrollTop = 0;
}

/** The arrow keys go from tab to tab. */
function moveInTabs(e) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    const all = [...e.currentTarget.children];
    all[(all.indexOf(document.activeElement) + step + all.length) % all.length].click();
}

// ─── Simple and Advanced ─────────────────────────────────────────────────────

function applyViewLevel(value) {
    state.viewLevel = ViewLevel.normaliseLevel(value);
    document.body.classList.toggle('view-simple', state.viewLevel === 'simple');
    for (const [id, { el }] of items) el.hidden = !ViewLevel.isVisible(state.viewLevel, id);
    level.textContent = state.viewLevel === 'simple' ? 'Show all screens' : 'Show fewer screens';
}

async function setViewLevel(value) {
    const r = await ask('viewLevelSet', value);
    if (!r.success) { showToast(`Not saved: ${r.error}`, 'error'); return; }
    applyViewLevel(value);
    // The screen that is open may have left the menu.
    if (items.get(placeOf(state.currentView).screen.id).el.hidden) switchTab(ViewLevel.startTab(value));
    else if (state.currentView !== 'chat') switchTab(state.currentView);
}

function toggleViewLevel() { return setViewLevel(state.viewLevel === 'advanced' ? 'simple' : 'advanced'); }
