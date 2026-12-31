// =============================================================================
// FILE: launcher/page/downloads.js
// PURPOSE:
//   Downloads: everything that is on its way, in one place, as in a library of
//   programs. Models, the Launcher's own update, and the installation or
//   update of a Coordinator. The menu shows how far it is on every screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, icon, state, views, head, action, chip, empty, meter, ask, reason, showToast, switchTab, menuNote, modelStore, chatWith, comingModel, ModelsView, DeployView, versionLabel */
/* exported openDeployStep, updateText, majorButtons, restartForUpdate, watchDownloads */

let deployRun = null; // what deploy-control.js does, or did last
let launcherUpdate = null; // the answer of updateStateGet

views.deploy = () => DeployView.render();

/** Opens the NETTRADES screen with a step, such as { action: 'backup' }. */
function openDeployStep(step) { DeployView.start(step); switchTab('deploy'); }

/** The organisation's rule for updates (#321), in words. */
const whatTheOrganisationSays = ({ by_themselves: come, wait_days: days }) => (!come ? 'Set by your organisation: no updates for now.'
    : `Set by your organisation: they come by themselves${days ? `, ${days === 1 ? 'a day' : `${days} days`} after a version is out` : ''}.`);

/** True when a new major version comes with the organisation's Coordinator. */
const followsCoordinator = (u) => Boolean(u && u.organisation && u.organisation.major);

/** When a new major version comes, in words. */
const whenAMajorComes = (u) => `It is a new major version, so something can work differently. It comes ${followsCoordinator(u) ? 'after your organisation\'s Coordinator has it' : 'only when you say so'}.`;

/** What the updater says, in words: { mode, state }. */
function updateText(u) {
    if (!u) return { mode: 'The update state is not available.', state: '' };
    const version = u.version || '(new)';
    const when = u.checkedAt ? `, checked ${new Date(u.checkedAt).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}` : '';
    return {
        mode: u.status === 'waiting' ? '' : u.enabled && u.organisation ? whatTheOrganisationSays(u.organisation) : u.enabled ? 'They come by themselves. Only an administrator can turn them off.' : `Updates do not come by themselves: ${u.reason || 'unknown reason'}.`,
        state: u.downloaded || u.status === 'downloaded' ? `Version ${version} is ready. It installs when NETTRADES closes or restarts.`
            : u.status === 'downloading' ? `Version ${version} is being downloaded${typeof u.percent === 'number' ? `: ${u.percent}%` : ''}.`
                : u.status === 'waiting' ? `Version ${version} is there. ${whenAMajorComes(u)}`
                : u.status === 'later' ? `Version ${version} is out. It comes on ${new Date(u.until).toLocaleDateString([], { dateStyle: 'medium' })}.`
                : u.status === 'checking' ? 'Looking for a new version…' : u.status === 'uptodate' ? `Up to date${when}.`
                    : u.status === 'error' ? `The last try failed: ${u.error || 'unknown error'}${when}.` : '',
        next: u.next && u.next !== u.version ? `Version ${u.next} is there too. ${whenAMajorComes(u)}` : '',
    };
}

/** What a person can do about a new major version. */
const majorButtons = (u, after = () => {}) => [
    !followsCoordinator(u) && action(`Get version ${u.next}`, async () => {
        const r = await ask('updateApprove', u.next);
        showToast(r.success ? 'It is on its way. You can go on working.' : `Not done: ${reason(r)}`, r.success ? 'success' : 'error', 9000);
        await after();
    }, 'btn-primary'),
    action('What changes', () => window.api.openExternal('https://github.com/nettrades/nettrades-platform/releases')),
].filter(Boolean);

async function restartForUpdate() {
    const r = await ask('installUpdateNow');
    if (!r.success) showToast(`Not restarted: ${reason(r)}`, 'error', 9000);
}

const models = ModelsView.bar(modelStore, { chat: chatWith });

views.downloads = function () {
    const others = h('div', { id: 'other-downloads' });
    const none = empty('download', 'Nothing is on its way', 'Models, updates and installations are here while they come.', action('Find a model', () => switchTab('models'), 'btn-primary'));
    const page = h('div', { class: 'stack' }, head('Downloads', 'You can go on working. Everything here continues in the background.'), models, others, none);
    const line = (picture, title, text, ...control) => h('div', { class: 'row' }, icon(picture), h('div', { class: 'row-what' }, h('strong', {}, title), text), control);

    page.draw = () => {
        const rows = [];
        const u = launcherUpdate;
        if (u && u.next) rows.push(line('refresh', `NETTRADES Launcher ${versionLabel(u.next)}`, h('p', {}, `${whenAMajorComes(u)} Until then, the updates of your version go on.`), majorButtons(u)));
        if (u && (u.downloaded || u.status === 'downloading')) {
            rows.push(line('refresh', `NETTRADES Launcher ${versionLabel(u.version)}`, [h('p', {}, updateText(u).state), u.status === 'downloading' && meter(u.percent || 0, 'Update of the Launcher')],
                u.downloaded && action('Restart now', restartForUpdate, 'btn-primary')));
        }
        if (deployRun) {
            const { running, code, cancelled, phase } = deployRun;
            rows.push(line('library', DeployView.titleOf(deployRun), h('p', {}, running ? (phase ? `${phase.name}…` : 'Working…') : ''),
                !running && chip(cancelled ? 'Cancelled' : code === 0 ? 'Done' : 'It did not work', cancelled ? '' : code === 0 ? 'good' : 'bad'), action('Show', () => switchTab('deploy'))));
        }
        fill(others, rows.length ? h('div', { class: 'rows' }, rows) : '');
        none.hidden = rows.length > 0 || modelStore.open().length > 0;
    };
    page.id = 'downloads-page';
    page.draw();
    return page;
};

/** The entry in the menu, and the open screen, after every change. */
function drawDownloads() {
    const page = document.getElementById('downloads-page');
    if (page) page.draw();
    const model = comingModel();
    const updating = launcherUpdate && launcherUpdate.status === 'downloading' ? { percent: launcherUpdate.percent || 0 } : null;
    const now = model || updating;
    if (now) menuNote('downloads', `${Math.round(now.percent)}%`, meter(now.percent, 'Download'));
    else menuNote('downloads', deployRun && deployRun.running ? '…' : '', (modelStore.state.ready.length > 0 || (launcherUpdate && (launcherUpdate.downloaded || (launcherUpdate.next && !followsCoordinator(launcherUpdate))))) ? h('span', { class: 'nav-dot', title: 'Something is ready' }) : null);
}

/** Called once, when the page starts. */
function watchDownloads() {
    const told = new Set(modelStore.state.ready);
    modelStore.watch(() => {
        for (const file of modelStore.state.ready.filter((f) => !told.has(f))) {
            told.add(file);
            const { name = file } = modelStore.open().find((x) => x.filename === file) || {};
            if (state.currentView !== 'downloads') showToast(`${name} is ready`, 'success', 12000, ['Chat', () => chatWith(file)]);
        }
        drawDownloads();
    });
    const lookUpdate = async () => { const r = await ask('updateStateGet'); launcherUpdate = r.success ? r : null; drawDownloads(); };
    window.api.onUpdateStatus(lookUpdate);
    const lookDeploy = async () => { const r = await ask('deployStatus'); deployRun = r.action ? r : null; drawDownloads(); };
    window.api.onDeployEvent((event) => {
        const phase = JSON.stringify(event.phase);
        if (event.end || !deployRun || !deployRun.running || phase !== JSON.stringify(deployRun.phase)) lookDeploy();
    });
    lookUpdate();
    lookDeploy();
}
