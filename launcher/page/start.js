// =============================================================================
// FILE: launcher/page/start.js
// PURPOSE:
//   Starts the page: the frame, the first screen, and what may come later on
//   any screen: an update that waits, and answers that come from somewhere
//   else than before.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global ConfirmPerson, state, ask, drawFrame, applyViewLevel, switchTab, offerWelcome, watchDownloads, showToast, restartForUpdate, versionLabel, modelStore, ViewLevel, TRACKS, EVENTS */

/** A waiting update, once in a day at most and until this Launcher is closed. */
let updateTold = false;
function tellUpdate({ notice, status, version }) {
    if (updateTold || !(notice || status === 'notice')) return;
    updateTold = true;
    showToast(`Restart to finish the update to NETTRADES ${versionLabel(version)}. It also installs when you close the app.`, 'info', 3600_000, ['Restart now', restartForUpdate], 'Later');
}

/** A new major version, once. */
function tellMajor({ status, version, tell }) {
    if (status !== 'waiting' || !tell) return;
    showToast(`NETTRADES ${versionLabel(version)} is there. It is a new major version, so you decide.`, 'info', 3600_000, ['Look at it', () => switchTab('updates')], 'Later');
}

/** Says when the Coordinator had to answer from another place than usual. */
const ROUTING_LOOK_MS = 15_000;
let lastEvent = null;
async function watchRouting() {
    if (state.viewLevel !== 'advanced' || document.hidden) return;
    const r = await ask('getRoutingEvents', 5);
    const latest = r.success && Array.isArray(r.events) ? r.events.at(-1) : null;
    if (!latest || latest.ts === lastEvent) return;
    const first = lastEvent === null;
    lastEvent = latest.ts;
    // What happened before the Launcher was open is no news.
    if (first || !String(latest.event).startsWith('failover_tier')) return;
    showToast(`${EVENTS[latest.event] || 'Changed to another place'}: ${(TRACKS[latest.track] || [latest.track])[0]}`, 'warning', 10_000, ['Show', () => switchTab('routing')]);
}

(async function start() {
    const [computer, level] = await Promise.all([ask('getPlatform'), ask('viewLevelGet')]);
    state.platform = computer.platform || '';
    state.version = computer.version || '';
    drawFrame();
    applyViewLevel(level.level);
    switchTab(ViewLevel.startTab(state.viewLevel));
    modelStore.refresh();
    watchDownloads();
    offerWelcome();
    window.api.onUpdateStatus(tellUpdate);
    window.api.onUpdateStatus(tellMajor);
    window.api.onSignIn(({ ended }) => { if (ended) showToast(`Your organisation: ${ended}`, 'warning', 10_000, ['Sign in', () => switchTab('settings')]); });
    window.api.onConfirmPerson(async () => ask('confirmPersonEnd', await ConfirmPerson.ask({ begin: () => ask('confirmPersonBegin'), cancel: () => ask('signInCancel') })));
    tellUpdate(await ask('getUpdateStatus'));
    setInterval(watchRouting, ROUTING_LOOK_MS);
}());
