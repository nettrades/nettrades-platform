// =============================================================================
// FILE: launcher/main/screens.js
// PURPOSE:
//   What the Launcher remembers about its screens: the Simple or Advanced
//   view (#300), and whether the welcome has been seen (#302).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const os = require('os');
const { nativeTheme } = require('electron');

const ViewLevel = require('../view-level');
const firstRun = require('../first-run');
const modelCatalog = require('../model-catalog');
const modeView = require('../mode-view');
const modelSource = require('../model-source');
const coordinatorModels = require('../coordinator-models');
const { registerSafe, logInfo, logError } = require('./context');
const { readConfig, changeConfig } = require('./config');
const { nodeCall } = require('./node');
const { coordinatorOffers, freeDisk } = require('./node-rules');

// Simple or Advanced view (#300). Stored in <userData>/config.json as
// viewLevel; see view-level.js. No saved value, or an unreadable file, is
// the Simple view.
registerSafe('view-level-get', async () => {
    try {
        return { success: true, level: ViewLevel.normaliseLevel(readConfig().viewLevel) };
    } catch (e) {
        logError(`Reading the view setting failed (Simple view used): ${e.message}`);
        return { success: true, level: 'simple' };
    }
});

registerSafe('view-level-set', async (_, level) => {
    if (!ViewLevel.validLevel(level)) {
        return { success: false, error: `the view must be one of ${ViewLevel.LEVELS.join(', ')}` };
    }
    try {
        changeConfig({ viewLevel: level });
        logInfo(`View set to ${level}`);
        return { success: true, level };
    } catch (e) {
        logError(`Saving the view setting failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

// Light, dark, or as the computer is set. Electron tells the page, which
// follows it (page/theme.js), and every window that the system draws.
const THEMES = ['system', 'light', 'dark'];

/** Before the window is made. What can't be read is as the computer is set. */
function useSavedTheme() {
    try {
        const { theme } = readConfig();
        if (THEMES.includes(theme)) nativeTheme.themeSource = theme;
    } catch (e) {
        logError(`Reading the colours failed: ${e.message}`);
    }
}

registerSafe('theme-get', () => ({ success: true, theme: nativeTheme.themeSource }));

registerSafe('theme-set', (_, theme) => {
    if (!THEMES.includes(theme)) return { success: false, error: `the colours must be one of ${THEMES.join(', ')}` };
    try {
        changeConfig({ theme });
        nativeTheme.themeSource = theme;
        return { success: true, theme };
    } catch (e) {
        logError(`Saving the colours failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

registerSafe('first-run-get', async () => {
    let done = false;
    try {
        done = readConfig().firstRunDone === true;
    } catch (e) {
        logError(`Reading the first-run setting failed (welcome shown): ${e.message}`);
    }
    let gpuResult = null;
    let gpuError = '';
    try {
        const r = await nodeCall((c) => c.gpus());
        if (r && r.success) gpuResult = r.data;
        else gpuError = (r && r.error) || 'the NODE did not answer';
    } catch (e) {
        gpuError = e.message;
    }
    // The operational mode, for the welcome's sentence about where questions
    // go. A failure is shown as such; it never becomes a promise.
    let health = null;
    try {
        health = await nodeCall((c) => c.health());
    } catch (e) {
        health = { success: false, error: e.message };
    }
    const totalRamBytes = os.totalmem();
    // macOS counts memory it can give back at once as used, so its free
    // figure would raise a false alarm there.
    const freeRamBytes = process.platform === 'darwin' ? undefined : os.freemem();
    const policy = await nodeCall((c) => c.policyGet());
    const own = modelSource.ownModels(policy);
    const cacheOnly = modelSource.inForce(policy) === 'cache';
    const can = coordinatorModels.join(modelCatalog.CATALOG, (await coordinatorOffers()).offers, cacheOnly).filter((e) => own.allows(e.sha256) && (!cacheOnly || e.atCoordinator));
    const rec = firstRun.recommend({ catalog: can, gpuResult, gpuError, totalRamBytes, freeRamBytes, freeDiskBytes: await freeDisk() });
    const entry = rec.entry && { id: rec.entry.id, name: rec.entry.name, quant: rec.entry.quant,
        maker: rec.entry.maker, about: rec.entry.about, licence: rec.entry.licence,
        filename: rec.entry.filename, approx_size_bytes: rec.entry.approx_size_bytes,
        sources: rec.entry.sources.map((x) => ({ id: x.id, label: x.label })) };
    logInfo(`[first-run] recommended ${entry ? entry.id : 'nothing'} (${rec.kind}, budget ${rec.budgetMiB} MiB)`);
    return { success: true, done, hardware: firstRun.hardwareSummary({ gpuResult, gpuError, totalRamBytes }),
        privacy: modeView.welcomeLine(health),
        recommendation: { entry, fits: rec.fits, reason: rec.reason, now: rec.now } };
});

registerSafe('first-run-set', async (_, done) => {
    if (typeof done !== 'boolean') return { success: false, error: 'done must be true or false' };
    try {
        changeConfig({ firstRunDone: done });
        logInfo(`[first-run] welcome ${done ? 'finished' : 'reset'}`);
        return { success: true, done };
    } catch (e) {
        logError(`Saving the first-run setting failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

module.exports = { useSavedTheme };
