// =============================================================================
// FILE: launcher/main/computer.js
// PURPOSE:
//   This computer: its system, its graphics cards as the NODE sees them, and
//   on Windows the Linux system (WSL) that a Coordinator needs.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const os = require('node:os');
const { app } = require('electron');
const { execFile } = require('child_process');
const { registerSafe } = require('./context');
const { currentServerUrl } = require('./server-address');
const { nodeCall, withNodeError } = require('./node');

const WINDOWS = process.platform === 'win32';

registerSafe('get-platform', () => ({
    platform: process.platform, arch: process.arch, version: app.getVersion(), isPackaged: app.isPackaged, proxyUrl: currentServerUrl(),
}));

/** The graphics cards: { gpus, error }. An error is a reason, not "none". */
async function readGpus() {
    const r = withNodeError(await nodeCall((c) => c.gpus()));
    const list = r.success && r.data && Array.isArray(r.data.gpus) ? r.data.gpus : null;
    if (!list) return { gpus: [], error: `The graphics cards of this computer: ${r.error || 'the NODE did not say'}` };
    return { error: null, gpus: list.map((g) => ({
        index: g.index, vendor: g.vendor, model: g.name, memory_mb: g.vram_total_mib, free_mb: g.vram_free_mib,
        percent: g.util_percent, degrees: g.temp_c,
    })) };
}

registerSafe('computer-state', async () => ({ ...(await readGpus()), memory_mb: Math.round(os.totalmem() / 1024 ** 2) }));

// WSL, the Linux system in Windows. Installing it needs an administrator:
// Windows asks for that itself.
const run = (program, args) => new Promise((resolve) => {
    execFile(program, args, { windowsHide: true, encoding: 'utf8' }, (error, out, err) => resolve({ ok: !error, out, error: (err || (error && error.message) || '').trim() }));
});
const asAdministrator = (words) => run('powershell', ['-NoProfile', '-Command', `Start-Process wsl -ArgumentList '${words}' -Verb RunAs -Wait`]);

for (const [name, words] of [['install-wsl', '--install --no-distribution'], ['install-ubuntu', '--install -d Ubuntu-24.04']]) {
    registerSafe(name, async () => {
        if (!WINDOWS) return { success: false, error: 'Only Windows needs this.' };
        const r = await asAdministrator(words);
        return { success: r.ok, error: r.error };
    });
}

module.exports = { readGpus };
