// =============================================================================
// FILE: launcher/main/server-address.js
// PURPOSE:
//   The addresses of the Coordinator and of its web server, kept in
//   config.json. A new one is checked, and confirmed by the person, before
//   the Launcher sends anything there.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { dialog } = require('electron');
const ipcValidate = require('../ipc-validate');
const { getWindow, registerSafe, logInfo, logError } = require('./context');
const { readConfig, changeConfig } = require('./config');

// Proxy URL (can be overridden via environment or settings)
let PROXY_URL = process.env.PROXY_URL || 'http://localhost:8090';

// Proxy URL Config

function loadProxyUrlFromConfig() {
    try {
        const { proxyUrl } = readConfig();
        if (!proxyUrl) return;
        PROXY_URL = proxyUrl;
        logInfo(`Loaded proxy URL from config: ${PROXY_URL}`);
    } catch (error) {
        logError(`Error loading config: ${error.message}`);
    }
}

function saveProxyUrlToConfig(url) {
    try {
        changeConfig({ proxyUrl: url });
        logInfo(`Saved proxy URL to config: ${url}`);
    } catch (error) {
        logError(`Error saving config: ${error.message}`);
    }
}

// The Launcher sends API keys to the hub and server
// URLs, so the renderer may not silently point them at another machine
// (security review H3, ADR-022). Where the host is decides the rule:
//   this computer  - http or https, saved as it is;
//   anywhere else  - https only (#192: a local network or VPN is not
//                    trusted to carry keys in the clear), after the user
//                    confirms in a native dialog.
// The dialog cannot be answered by a script in the page. A host name is
// looked up now; every address it resolves to must be loopback for http.
// Returns { url } or { error }.
async function approveServiceUrl(label, currentUrl, nextUrl) {
    const checked = ipcValidate.checkServiceUrl(nextUrl);
    if (checked.error) return { error: `${label}: ${checked.error}` };
    const scope = await ipcValidate.classifyHost(checked.hostname);
    if (scope === 'loopback') return { url: checked.url };
    // Plain http only to this computer (#192).
    const refusal = ipcValidate.plainHttpRefusal(label, checked, scope);
    if (refusal) return { error: refusal };
    if (!ipcValidate.needsConfirmation(currentUrl, checked.url)) return { url: checked.url };
    const where = scope === 'private' ? 'a machine on your local network' : 'a server on the internet';
    const detail = [
        `New: ${checked.url}`,
        currentUrl ? `Current: ${currentUrl}` : null,
        '',
        'The Launcher will send its API keys and passwords to this server.',
    ].filter((l) => l !== null).join('\n');
    const options = {
        type: 'warning',
        buttons: ['Cancel', 'Use this server'],
        defaultId: 0,
        cancelId: 0,
        noLink: true,
        title: 'Confirm server change',
        message: `Change the ${label} to ${where}?`,
        detail,
    };
    const parent = getWindow();
    const { response } = parent
        ? await dialog.showMessageBox(parent, options)
        : await dialog.showMessageBox(options);
    if (response !== 1) {
        logInfo(`${label} change to ${checked.origin} cancelled by the user`);
        return { error: `${label} not changed.` };
    }
    return { url: checked.url };
}

const HUB_URL_LABELS = { dynamo_url: 'Dynamo URL', langgraph_url: 'LangGraph URL' };

// Hub-level configuration: the Launcher can be pointed at a different hub
// (e.g. the Blackwell or a Contabo stand-in) without rebuilding. The values
// are stored alongside proxyUrl in the same config file.
const DEFAULT_HUB_CONFIG = {
    dynamo_url: process.env.DYNAMO_URL || 'http://localhost:8001/v1',
    langgraph_url: process.env.LANGGRAPH_URL || 'http://localhost:8000',
};

function loadHubConfig() {
    try {
        return { ...DEFAULT_HUB_CONFIG, ...(readConfig().hub || {}) };
    } catch (e) {
        logError(`loadHubConfig failed: ${e.message}`);
        return { ...DEFAULT_HUB_CONFIG };
    }
}

registerSafe('get-hub-config', () => loadHubConfig());

registerSafe('save-hub-config', async (_evt, hub) => {
    try {
        if (!hub || typeof hub !== 'object') return { success: false, error: 'No hub configuration provided' };
        const current = loadHubConfig();
        const updates = {};
        for (const [key, value] of Object.entries(hub)) {
            if (!(key in HUB_URL_LABELS)) return { success: false, error: `Unknown hub setting: ${key}` };
            if (value === undefined || value === null || value === '') continue;
            const approved = await approveServiceUrl(HUB_URL_LABELS[key], current[key], value);
            if (approved.error) return { success: false, error: approved.error };
            updates[key] = approved.url;
        }
        const { hub: saved } = changeConfig({ hub: { ...DEFAULT_HUB_CONFIG, ...(readConfig().hub || {}), ...updates } });
        logInfo(`saved hub config: ${JSON.stringify(saved)}`);
        return { success: true, hub: saved };
    } catch (e) {
        logError(`save-hub-config failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

// get-server-url handler
registerSafe('get-server-url', () => {
    return PROXY_URL;
});

/** Makes this the Coordinator's address, once it is checked and, where it is a new one, confirmed. */
async function chooseServerUrl(url) {
    if (!url) return { success: false, error: 'No URL provided' };
    const approved = await approveServiceUrl('server URL', PROXY_URL, url);
    if (approved.error) return { success: false, error: approved.error };
    PROXY_URL = approved.url;
    saveProxyUrlToConfig(PROXY_URL);
    return { success: true };
}

registerSafe('save-server-url', (_event, url) => chooseServerUrl(url));

module.exports = { currentServerUrl: () => PROXY_URL, chooseServerUrl, loadProxyUrlFromConfig, loadHubConfig };
