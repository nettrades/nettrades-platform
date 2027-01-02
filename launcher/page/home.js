// =============================================================================
// FILE: launcher/page/home.js
// PURPOSE:
//   Home: how things are, in one look, and the one next step. Below it what
//   needs attention, the operational mode, and a tile for each thing that a
//   person may want to look after.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, icon, state, views, action, chip, meter, setting, gigabytes, reason, ask, switchTab, showToast, modelStore, PolicyView, openDialog, closeDialog, chatWith, operationalMode, updateText, restartForUpdate, versionLabel, ModelsView */
/* exported homeState */

/**
 * What Home says first: { kind, title, text, does }. node is the answer of
 * nodeStatus, models the state of the store, coming the downloads.
 */
function homeState(node, models, coming) {
    if (!node) return { kind: '', title: 'One moment…', text: 'NETTRADES is starting.' };
    const engine = node.data && node.data.engine_check;
    if (!node.success) return { kind: 'bad', title: 'Your AI is not running', text: node.error || 'The program that answers did not start.', does: 'again' };
    if (engine && engine.done && !engine.ok) return { kind: 'bad', title: 'This computer can’t run a model yet', text: engine.error };
    const pause = PolicyView.pauseText(node.data && node.data.paused_until);
    if (pause) return { kind: 'warn', title: `Paused ${pause}`, text: 'The memory of the graphics card is free for other programs. Programs that use NETTRADES get no answers now. You can still ask in the chat: the model starts for it, and stops a minute after the answer.', does: 'goOn' };
    const heat = PolicyView.heatText(node.data);
    if (heat) return { kind: 'warn', title: 'The graphics card is too hot', text: heat };
    const list = models.models || [];
    const nameOf = (file) => { const m = list.find((x) => x.id === file); return (m && m.name) || String(file).replace(/\.gguf$/i, ''); };
    if (models.starting) return { kind: 'warn', title: `Starting ${nameOf(models.starting)}…`, text: 'This can take a minute. You can write your question already.', does: 'chat' };
    if (list.length) {
        return models.loaded
            ? { kind: 'good', title: 'Your AI is ready', text: `${nameOf(models.loaded)} is loaded. Your questions stay on this computer.`, does: 'chat' }
            : { kind: 'good', title: 'Your AI is ready', text: 'The model starts by itself with your first question. Your questions stay on this computer.', does: 'chat' };
    }
    if (coming) return { kind: 'warn', title: `${coming.name} is on its way`, text: 'You can chat as soon as it is here. Everything else can go on meanwhile.', percent: coming.percent, does: 'downloads' };
    if (models.models === null) return { kind: '', title: 'One moment…', text: 'NETTRADES is looking for your models.' };
    return { kind: 'warn', title: 'Choose your first model', text: 'A model is what answers you. Download one once, and it works without the internet. Nothing you write leaves this computer.', does: 'welcome' };
}

/** The download that is furthest, for Home and the menu: { name, percent } or null. */
function comingModel() {
    for (const { filename, name } of modelStore.open()) {
        const p = modelStore.progressOf(filename);
        if (p.is === 'starting' || p.is === 'running') return { name, percent: p.job && p.job.total_bytes > 0 ? (100 * p.job.downloaded_bytes) / p.job.total_bytes : 0 };
    }
    return null;
}

views.home = function () {
    const DOES = {
        chat: () => [action('Start a chat', () => switchTab('chat'), 'btn-primary btn-lg')],
        downloads: () => [action('Show the download', () => switchTab('downloads'), 'btn-primary btn-lg')],
        welcome: () => [action('Get a model', () => window.showWelcome(), 'btn-primary btn-lg'), action('Choose myself', () => switchTab('models'), 'btn-lg')],
        goOn: () => [action('Continue now', () => pause(null), 'btn-primary btn-lg')],
        again: () => [action('Try again', look, 'btn-primary btn-lg')],
    };
    const hero = h('section', { class: 'hero', 'aria-label': 'How things are' });
    const attention = h('section', { class: 'attention', 'aria-label': 'Needs attention', hidden: '' });
    const tiles = h('div', { class: 'tiles' });
    const page = h('div', { class: 'stack home' }, hero, attention, operationalMode('home'), tiles);
    let node = null;
    let computer = null;
    let update = null;
    let mode = null;

    async function pause(which) {
        const r = await ask('nodePolicySet', { paused_until: PolicyView.pauseUntil(which) });
        if (!r.success) showToast(`Not changed: ${reason(r)}`, 'error', 10000);
        await look();
    }
    /** Three buttons, because a list that does something at once is easy to press by mistake. */
    const askPause = () => openDialog([h('h2', {}, 'Pause NETTRADES'),
        h('p', {}, 'For a game, or another program that needs the graphics card. The model stops within some seconds; an answer that is being written has 15 seconds to end.'),
        h('div', { class: 'buttons' }, PolicyView.PAUSES.map(([which, text]) => action(text, async () => { closeDialog(); await pause(which); })), action('Cancel', closeDialog))], { label: 'Pause NETTRADES' });

    function drawHero() {
        const s = homeState(node, modelStore.state, comingModel());
        const shown = JSON.stringify(s);
        if (hero.dataset.shown === shown) return;
        hero.dataset.shown = shown;
        fill(hero, h('div', { class: 'hero-text' },
            h('h2', { role: 'status' }, h('span', { class: `state-dot ${s.kind}` }), h('span', {}, s.title)), h('p', {}, s.text),
            s.percent !== undefined && meter(s.percent, s.title)),
        s.does && h('div', { class: 'buttons' }, DOES[s.does]()));
    }

    function drawAttention() {
        const rows = [];
        const row = (title, text, ...control) => rows.push(h('div', { class: 'row' }, icon('alert'), h('div', { class: 'row-what' }, h('strong', {}, title), h('p', {}, text)), control));
        if (node && node.tokenWarning) row('No keyring on this computer', node.tokenWarning);
        if (node && node.service && node.updateAvailable) {
            row('The background program is older than the Launcher', 'It answers other programs while the Launcher is closed.', action('Update it', async () => {
                const r = await ask('nodeInstallService');
                if (!r.success) showToast(`Not updated: ${reason(r)}`, 'error', 10000);
                await look();
            }));
        }
        if (modelStore.state.gpuError) row('The graphics card could not be read', modelStore.state.gpuError);
        if (node && node.data && node.data.card_not_used) row('The graphics card isn\'t used', node.data.card_not_used); // the NODE's words (#934)
        attention.hidden = !rows.length;
        fill(attention, h('div', { class: 'rows' }, rows));
    }

    const tile = (picture, title, inside, ...actions) => h('section', { class: 'card tile' }, h('h3', {}, icon(picture), title), inside, h('div', { class: 'buttons' }, actions));

    function drawTiles() {
        const { models } = modelStore.state;
        const enrolled = node && node.data && node.data.coordinator && node.data.coordinator.enrolled;
        const leads = mode && mode.scope === 'organisation';
        const updateWords = updateText(update);
        const updateActions = [];
        if (update && update.next && !followsCoordinator(update)) updateActions.push(action('Look at it', () => switchTab('updates'), 'btn-primary'));
        if (update && update.downloaded) updateActions.push(action('Restart now', restartForUpdate, 'btn-primary'));
        else if (!update || !update.next || followsCoordinator(update)) updateActions.push(action('Update settings', () => switchTab('updates')));
        fill(tiles,
            tile('chip', 'This computer', computer ? [
                computer.gpus.map((g) => h('div', { class: 'gpu' }, h('span', {}, g.model), h('span', { class: 'muted' }, `${gigabytes(g.memory_mb - g.free_mb)} of ${gigabytes(g.memory_mb)} used`),
                    meter(g.memory_mb ? (100 * (g.memory_mb - g.free_mb)) / g.memory_mb : 0, `Memory of ${g.model} in use`))),
                !computer.gpus.length && h('p', { class: 'muted' }, computer.error || 'No graphics card was found. Models run on the processor, which is slower.'),
                computer.memory_mb && h('p', { class: 'muted' }, `${gigabytes(computer.memory_mb)} of memory`),
            ] : h('p', { class: 'muted' }, 'Looking…'), node && node.success && !PolicyView.pauseText(node.data && node.data.paused_until) && action('Pause NETTRADES…', askPause)),
            tile('models', 'Models', h('p', { class: 'muted' }, models === null ? (modelStore.state.error ? 'They could not be read.' : 'Looking…') : models.length ? `${models.length === 1 ? 'One model is' : `${models.length} models are`} on this computer.` : 'None on this computer yet.'),
                action('Open Models', () => switchTab('models'))),
            enrolled || leads
                ? tile('organisation', 'Your organisation', h('p', { class: 'muted' }, leads ? 'This Launcher looks after a Coordinator.' : 'This computer belongs to a Coordinator. It decides about the mode, the models and the updates.'),
                    action('Open the web interface', async () => window.api.openExternal(await window.api.getServerUrl())), leads && action('Look after it', () => switchTab('org-models')))
                : tile('organisation', 'For a team', h('p', { class: 'muted' }, 'One AI for several people, with accounts, documents and a web address of your own. It runs on this computer or on a server.'),
                    action('See how', () => switchTab('deploy'))),
            tile('refresh', 'Updates', update ? h('p', { class: 'muted' }, [updateWords.state, updateWords.next].filter(Boolean).join(' ') || updateWords.mode) : h('p', { class: 'muted' }, 'Looking…'),
                ...updateActions));
    }

    const draw = () => { drawHero(); drawAttention(); drawTiles(); };
    async function look() {
        const put = (name, then) => ask(name).then((r) => { then(r); if (page.isConnected) draw(); });
        await Promise.all([put('nodeStatus', (r) => { node = r; state.node = r; }), put('computerState', (r) => { computer = r.gpus ? r : { gpus: [], error: reason(r) }; }),
            put('updateStateGet', (r) => { update = r.success ? r : { status: 'error', error: reason(r) }; }), put('operationalModeGet', (r) => { mode = r; })]);
    }
    let stopWatchingUpdate = null;
    async function lookUpdate() {
        if (!page.isConnected) {
            if (stopWatchingUpdate) stopWatchingUpdate();
            stopWatchingUpdate = null;
            return;
        }
        const r = await ask('updateStateGet');
        update = r.success ? r : { status: 'error', error: reason(r) };
        if (page.isConnected) drawTiles();
    }
    // Drawn again with each change of the models or of the update, as long as
    // it is on the screen.
    const off = modelStore.watch(() => { if (page.isConnected) { drawHero(); drawTiles(); } else if (page.dataset.shown) off(); });
    page.lookAgain = look;
    stopWatchingUpdate = window.api.onUpdateStatus(lookUpdate);
    draw();
    queueMicrotask(() => { page.dataset.shown = 'yes'; look(); });
    return page;
};
