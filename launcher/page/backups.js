// =============================================================================
// FILE: launcher/page/backups.js
// PURPOSE:
//   Library, Backups: those of this Coordinator, making one now, and going
//   back to one. Making and restoring are steps of the NETTRADES screen
//   (deploy-view.js): it shows the command, asks, and says how far it is.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, icon, views, head, action, empty, problem, timeAgo, ask, reason, openDeployStep, switchTab, ModelsView */

views.backup = function () {
    const list = h('div', { id: 'backups' }, h('p', { class: 'muted' }, 'Looking…'));
    async function draw() {
        const r = await ask('listBackups');
        if (!r.success) {
            fill(list, /no coordinator|not installed/i.test(reason(r))
                ? empty('shield', 'No Coordinator on this computer', 'After an installation, a backup is made every night and listed here.', action('Install one', () => switchTab('deploy'), 'btn-primary'))
                : problem('The backups can’t be shown', reason(r), draw));
            return;
        }
        if (!r.backups.length) { fill(list, empty('shield', 'No backup yet', 'One is made every night. You can also make one now.', action('Back up now', make, 'btn-primary'))); return; }
        const [{ created }] = r.backups;
        const old = Date.now() - created > 2 * 86400_000;
        fill(list, h('p', { class: `note ${old ? 'warn' : ''}` }, old ? `The newest backup is from ${timeAgo(created)}. One should be made every night: look at "Check everything".` : `The newest backup is from ${timeAgo(created)}.`),
            h('div', { class: 'rows section' }, r.backups.map((b) => h('div', { class: 'row backup' }, icon('shield'),
                h('div', { class: 'row-what' }, h('strong', {}, new Date(b.created).toLocaleString([], { dateStyle: 'full', timeStyle: 'short' })), h('p', {}, `${ModelsView.sizeText(b.size)} · ${b.name}`)),
                action('Restore…', () => openDeployStep({ action: 'restore', backup: b.name }), '', { 'aria-label': `Restore the backup from ${new Date(b.created).toLocaleString()}` })))));
    }
    const make = () => openDeployStep({ action: 'backup' });
    draw();
    return h('div', {}, head('Backups', 'The databases, files and settings of this Coordinator, encrypted passwords included. Keep a copy on another computer too.',
        action('Refresh', draw), action('Back up now', make, 'btn-primary')), list);
};
