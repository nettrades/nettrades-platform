// =============================================================================
// FILE: launcher/page-actions.js
// PURPOSE:
//   One click listener for the whole Launcher page. Buttons and other
//   elements say what they do with data attributes instead of inline
//   onclick="..." code:
//
//       <button data-action="refreshModels">
//       <button data-action="restoreBackup" data-arg="${escapeHtml(path)}">
//
//   On a click, the listener finds the nearest element with data-action and
//   calls the page function of that name with the data-arg (and data-arg2)
//   text, if present. Only names in PAGE_ACTIONS or API_ACTIONS can be
//   called; anything else is ignored and logged. Arguments are plain text
//   read from the attributes, never code.
//
//   Removing inline handlers is a step towards a strict Content Security
//   Policy for the page (script-src 'self'), which blocks inline code
//   (issue #195).
//
//   Loaded by index.html with <script src="page-actions.js"> before the page
//   script. The page functions are looked up when the click happens, so they
//   may be defined after this file runs. Under Node (tests) the module
//   exports dispatch() and the lists instead of attaching a listener.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    // Page functions (globals defined by index.html) that data-action may name.
    const PAGE_ACTIONS = new Set([
        'addVPNPeer',
        'askQuestion',
        'bookGPU',
        'clearChat',
        'clearInstallLog',
        'closeModal',
        'confirmInstallWSL',
        'copyInstallLog',
        'createBackup',
        'createEmergencyUser',
        'downloadModel',
        'installModule',
        'installUbuntu',
        'installWSL',
        'loadEmergencyAudit',
        'loadEmergencyUsers',
        'markGoodAnswer',
        'openApp',
        'openWSLTerminal',
        'refreshCluster',
        'refreshContainers',
        'refreshHardwareProfile',
        'refreshLogs',
        'refreshModels',
        'refreshMonitor',
        'refreshQueue',
        'refreshRouting',
        'refreshVPN',
        'regenerateCredentials',
        'relaunchCluster',
        'removeVPNPeer',
        'restartAllContainers',
        'restartContainer',
        'restoreBackup',
        'revokeEmergencyUser',
        'rotateCredential',
        'runBackupRemote',
        'runQuickSetup',
        'runSystemCheck',
        'saveBackupConfig',
        'saveHubSettings',
        'saveSettings',
        'sendMessage',
        'stopMessage',
        'showListGPU',
        'showWelcome',
        'startAllContainers',
        'startContainer',
        'startTraining',
        'stopAllContainers',
        'stopContainer',
        'submitRegisterGPU',
        'submitVPNPeer',
        'switchTab',
        'testBackupRemote',
        'toggleViewLevel',
        'viewContainerLogs',
        'viewCredentials',
    ]);

    // Window controls and links, provided by preload.js as window.api.
    const API_ACTIONS = {
        'api.minimize': (win) => win.api.minimize(),
        'api.maximize': (win) => win.api.maximize(),
        'api.close': (win) => win.api.close(),
        // main.js checks the URL again (http and https only).
        'api.openExternal': (win, url) => win.api.openExternal(url),
    };

    // data-arg and data-arg2, only when present, so a function's default
    // parameters still apply when an element passes no argument.
    function argsOf(el) {
        const args = [];
        if (el.hasAttribute('data-arg')) args.push(el.getAttribute('data-arg'));
        if (el.hasAttribute('data-arg2')) args.push(el.getAttribute('data-arg2'));
        return args;
    }

    // Run the action named by el's data-action. Returns what the action
    // returns (a promise for async page functions), or undefined when the
    // name isn't allowed.
    function dispatch(el, win) {
        const name = el.getAttribute('data-action');
        if (Object.prototype.hasOwnProperty.call(API_ACTIONS, name)) {
            return API_ACTIONS[name](win, ...argsOf(el));
        }
        if (PAGE_ACTIONS.has(name) && typeof win[name] === 'function') {
            return win[name](...argsOf(el));
        }
        if (win.console) win.console.warn(`Ignored unknown page action: ${String(name).slice(0, 80)}`);
        return undefined;
    }

    function install(doc, win) {
        doc.addEventListener('click', (event) => {
            const target = event.target;
            const el = target && target.closest ? target.closest('[data-action]') : null;
            if (el) dispatch(el, win);
        });
    }

    if (typeof module === 'object' && module.exports) {
        module.exports = { dispatch, PAGE_ACTIONS, API_ACTIONS };
    } else {
        install(root.document, root);
    }
})(typeof window !== 'undefined' ? window : globalThis);
