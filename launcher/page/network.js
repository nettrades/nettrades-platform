// =============================================================================
// FILE: launcher/page/network.js
// PURPOSE:
//   Library, Private network: WireGuard, the encrypted network between the
//   computers of an organisation over the internet. This computer's own
//   connection comes from the NODE. Which devices may connect to a Coordinator
//   is in Organisation, Private network (wireguard-admin.js).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, views, head, chip, action, setting, ask, reason, showToast, switchTab */

views.vpn = function () {
    const mine = h('div', { class: 'rows' }, h('p', { class: 'row muted' }, 'Looking…'));

    async function drawMine() {
        const r = await ask('nodeWireGuardStatus');
        const { installed, running } = (r.success && r.data) || {};
        const act = (word, name) => action(word, async () => {
            const done = await ask('nodeWireGuardAction', name);
            if (!done.success) showToast(`It did not work: ${reason(done)}`, 'error', 9000);
            await drawMine();
        });
        fill(mine, setting('This computer', !r.success ? `Its connection is not looked after here: ${reason(r)}`
            : installed ? 'It is connected to its Coordinator through the private network.' : 'It has no private network. Joining a Coordinator over the internet sets one up by itself.',
        installed && chip(running ? 'Connected' : 'Off', running ? 'good' : 'warn'), installed && (running ? act('Disconnect', 'stop') : act('Connect', 'start'))));
    }

    drawMine();
    return h('div', {}, head('Private network', 'An encrypted network (WireGuard) between computers that meet over the internet. In one building it is not needed.', action('Refresh', drawMine)),
        mine, h('p', { class: 'muted' }, 'Which devices may connect to a Coordinator is in Organisation. ', action('Open it', () => switchTab('org-network'))));
};
