// =============================================================================
// FILE: launcher/main/backups.js
// PURPOSE:
//   The backups of the Coordinator on this computer. Making one and restoring
//   one are steps of the Deploy tab (deploy-control.js), which shows what they
//   do and how far they are.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { registerSafe } = require('./context');
const { inside } = require('./deploy');

// Size, time and name of each. The folder is that of scripts/backup.sh.
const LIST = 'cd ~/.nettrades/backups 2>/dev/null && for f in nettrades-backup-*.tar.gz nettrades-backup-*.tar.gz.gpg; do [ -f "$f" ] && stat -c "%s %Y %n" "$f"; done; true';

registerSafe('list-backups', async () => {
    const r = await inside(['sh', '-c', LIST]);
    if (r.code !== 0) return { success: false, error: r.err.trim() };
    const backups = r.out.split('\n').map((line) => /^(\d+) (\d+) (\S+)$/.exec(line)).filter(Boolean)
        .map(([, size, time, name]) => ({ name, size: Number(size), created: Number(time) * 1000 }));
    return { success: true, backups: backups.sort((a, b) => b.created - a.created) };
});
