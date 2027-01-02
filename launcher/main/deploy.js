// =============================================================================
// FILE: launcher/main/deploy.js
// PURPOSE:
//   The Deploy tab (#590): deploy-control.js looks, plans and runs. It also
//   runs what services and backups ask for, in the folder that it found.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const path = require('path');
const fs = require('fs');
const os = require('os');
const { app, dialog } = require('electron');
const { spawn } = require('child_process');
const { createDeploy, clean, asFile, fromFile, Refused } = require('../deploy-control');
const { getWindow, registerSafe, logInfo, send } = require('./context');
const { isPackaged, PROJECT_ROOT } = require('./coordinator-host');

const CATALOGUE = path.join('deploy', 'docker', 'catalogue.json');

const deploy = createDeploy({
    platform: process.platform,
    spawn,
    home: os.homedir(),
    // A Launcher that runs from a checkout installs that checkout.
    root: isPackaged ? null : PROJECT_ROOT,
    shipped: () => JSON.parse(fs.readFileSync(path.join(PROJECT_ROOT, CATALOGUE), 'utf8')),
    send: (event) => send('deploy-event', event),
});

let deploySeen = null; // what the page shows

registerSafe('deploy-look', async () => {
    deploySeen = await deploy.look();
    return deploySeen;
});

registerSafe('deploy-plan', (_, request) => (deploySeen ? deploy.plan(deploySeen, request) : { refused: 'Look at this computer first.' }));

registerSafe('deploy-go', async (_, request) => {
    logInfo(`Deploy: ${String(request.action)} ${String(request.setup || request.module || '')}`);
    const r = await deploy.go(request);
    logInfo(`Deploy ended: ${r.refused || (r.window ? 'in its own window' : `code ${r.code}`)}`);
    return r;
});

registerSafe('deploy-cancel', () => deploy.cancel());

registerSafe('deploy-status', () => deploy.status());

// A choice of modules as a file; the person chooses the place here, in the
// main process, so the page can't name one.
const CHOICE_FILE = [{ name: 'NETTRADES choice', extensions: ['json'] }];

registerSafe('deploy-save-choice', async (_, modules) => {
    try {
        const text = asFile(fromFile(asFile(modules), deploySeen.catalogue));
        const { canceled, filePath } = await dialog.showSaveDialog(getWindow(), {
            title: 'Save this choice', defaultPath: path.join(app.getPath('documents'), 'nettrades-modules.json'), filters: CHOICE_FILE,
        });
        if (canceled) return { saved: false };
        await fs.promises.writeFile(filePath, text);
        return { saved: true };
    } catch (e) {
        return { refused: e instanceof Refused ? e.message : `It could not be saved: ${e.message}` };
    }
});

registerSafe('deploy-load-choice', async () => {
    try {
        const { canceled, filePaths } = await dialog.showOpenDialog(getWindow(), { title: 'Load a choice', filters: CHOICE_FILE, properties: ['openFile'] });
        if (canceled) return {};
        if ((await fs.promises.stat(filePaths[0])).size > 65536) throw new Refused("This file isn't a saved choice of modules.");
        return { modules: fromFile(await fs.promises.readFile(filePaths[0], 'utf8'), deploySeen.catalogue) };
    } catch (e) {
        return { refused: e instanceof Refused ? e.message : `It could not be read: ${e.message}` };
    }
});

// For somebody who can't sign in any more (#905). The log says that it was
// done; the password is in the answer to the page only.
registerSafe('coordinator-new-password', async (_, request) => {
    const r = await deploy.newPassword(request);
    logInfo(`A new password on the Coordinator: ${r.success ? 'done' : 'not done'}`);
    return r;
});

// The updates of a Coordinator that was installed from a release come from its
// own updater, with hours of its own (docs/developer/coordinator-updates.md).
registerSafe('coordinator-updates', async () => {
    const r = await deploy.inside(['./scripts/nettrades', 'updates']);
    const plain = (words) => words.split('\n').map(clean).join('\n').trim();
    const text = plain(r.out);
    if (r.code === 0 && text) return { success: true, text };
    const older = /^Usage: nettrades/.test(text) || /No such file/.test(r.err);
    return { success: false, error: older ? 'This Coordinator is an older version. Update it first, in the Library.'
        : plain(r.err).split('\n').at(-1) || 'The Coordinator did not say how its updates are.' };
});

const deployRunning = () => { const run = deploy.status(); return !!run && run.running; };

module.exports = { inside: deploy.inside, deployRunning };
