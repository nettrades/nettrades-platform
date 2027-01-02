// =============================================================================
// FILE: launcher/main.js
// PURPOSE:
//   Starts the Launcher. Everything it does is in main/, one file per subject:
//
//     context.js            the window, the log, answering the page
//     config.js             what the Launcher remembers
//     window.js             the window and its buttons
//     screens.js            the view a person chose, and the welcome
//     updates.js            the Launcher's own updates
//     chat-streams.js       answers on their way to the page
//
//     node.js               the NODE's program on this computer
//     idle.js              tells the NODE whether somebody uses the computer
//     node-rules.js         where models may come from, and what fits
//     node-models.js        its models        node-chat.js      a chat with one
//     node-agent.js         folders for one   node-questions.js the changes it asks for
//                           node-programs.js  programs with tools
//                           node-documents.js  documents for the assistant
//     model-search.js       more models       node-settings.js  its settings
//
//     server-address.js     where the Coordinator is
//     sign-in.js            who is signed in to it
//     coordinator.js        what the Coordinator says
//     coordinator-chat.js   a chat with one of its models
//     connected-tools.js    its connected systems, for a model on this computer
//     join-tokens.js        tokens for computers that join it
//
//     coordinator-host.js   a Coordinator on this computer: files, .env, Docker
//     deploy.js             installing and changing it
//     containers.js  backups.js  docker-models.js
//     computer.js           what this computer has
//
//   A file answers the page with registerSafe('name', ...) from context.js,
//   and preload.js offers that name to the page. Loading a file is enough to
//   add its answers. The page itself is index.html.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { app, BrowserWindow, protocol } = require('electron');
const updater = require('./updater');
const pageProtocol = require('./page-protocol');
const { logInfo } = require('./main/context');
const { createWindow } = require('./main/window');
const { turnOffSpellChecker, startSpelling } = require('./main/spelling');
const { startNodeDaemon } = require('./main/node');
const { startIdleReports } = require('./main/idle');
const { useSavedTheme } = require('./main/screens');
const { setupAutoUpdater, checkForUpdatesSafe } = require('./main/updates');
const { loadProxyUrlFromConfig } = require('./main/server-address');
for (const part of ['node-models', 'node-chat', 'node-chats', 'node-presets', 'node-agent', 'node-questions', 'node-programs', 'node-documents', 'model-search', 'node-settings', 'coordinator', 'coordinator-chat', 'connected-tools', 'join-tokens',
    'deploy', 'containers', 'backups', 'docker-models', 'computer']) require(`./main/${part}`);

app.disableHardwareAcceleration(); // prevents SharedImage errors on WSL

pageProtocol.register(protocol); // only possible before the app is ready

// Every session starts without it: the updater has one of its own.
app.on('session-created', turnOffSpellChecker);

app.whenReady().then(() => {
    pageProtocol.serve(protocol);
    startSpelling();
    loadProxyUrlFromConfig();
    useSavedTheme();
    createWindow();
    logInfo(`NETTRADES Launcher ${app.getVersion()} started on ${process.platform}${app.isPackaged ? '' : ' from its source'}`);

    // The first run starts the NODE's program; later ones find it running. A
    // checkout without it is normal, and no error.
    if (process.env.NETTRADES_NO_NODE_DAEMON !== '1') {
        startNodeDaemon().then(startIdleReports).catch((e) => logInfo(`Node daemon not started: ${e.message}`));
    }

    // Off for a run from the source, a portable copy and a .deb: updater.js.
    if (setupAutoUpdater()) setTimeout(checkForUpdatesSafe, updater.FIRST_CHECK_DELAY_MS);
});

app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
});

app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
});
