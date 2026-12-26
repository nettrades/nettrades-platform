// =============================================================================
// FILE: launcher/page/network.js
// PURPOSE:
//   Library, Private network: WireGuard, the encrypted network between the
//   computers of an organisation over the internet. This computer's own
//   connection comes from the NODE; computers that connect to this one are
//   kept by scripts/wireguard-manager.sh. Reading them needs an administrator,
//   so where that isn't free the page says which command to run.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, views, head, chip, action, setting, ask, reason, askFirst, showToast, copyButton */

views.vpn = function () {
    const mine = h('div', { class: 'rows' }, h('p', { class: 'row muted' }, 'Looking…'));
    const others = h('div', { id: 'vpn-peers' }, h('p', { class: 'muted' }, 'Looking…'));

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

    async function drawOthers() {
        const r = await ask('vpnPeers');
        if (!r.success) {
            fill(others, h('p', { class: 'muted' }, r.command ? 'Reading it needs an administrator. In a terminal, this command shows it:' : reason(r)),
                r.command && h('div', { class: 'connect-line' }, h('code', { class: 'connect-value' }, r.command), copyButton(r.command)));
            return;
        }
        fill(others, r.peers.length
            ? h('div', { class: 'rows' }, r.peers.map((p) => h('div', { class: 'row' }, h('div', { class: 'row-what' }, h('strong', {}, p.address), h('p', { class: 'mono' }, p.key)),
                chip(p.seen ? `Heard from ${p.seen}` : 'Not heard from yet', p.seen ? 'good' : ''))))
            : h('p', { class: 'muted' }, 'No computer yet.'), form());
    }

    function form() {
        const name = h('input', { type: 'text', 'aria-label': 'Name of the computer', placeholder: 'Name, for example laptop', maxlength: '32' });
        const ip = h('input', { type: 'text', 'aria-label': 'Its address in the private network', placeholder: 'Address (it may stay empty)' });
        const change = async (api, args, done) => {
            const r = await ask(api, ...args);
            showToast(r.success ? done : `It did not work: ${reason(r)}`, r.success ? 'success' : 'error', 9000);
            if (r.success) await drawOthers();
        };
        return h('div', { class: 'connect-form' }, name, ip,
            action('Add', () => change('vpnAddPeer', [name.value.trim(), ip.value.trim() || undefined], `${name.value.trim()} is added. Its settings are in /etc/wireguard/clients.`), 'btn-primary'),
            action('Remove', async () => {
                const who = name.value.trim();
                if (!who) { showToast('Type the name of the computer first', 'warning'); return; }
                if (await askFirst(`Remove ${who}?`, 'It can no longer reach this computer through the private network.', 'Remove', 'btn-danger')) await change('vpnRemovePeer', [who], `${who} is removed`);
            }));
    }
    const draw = () => Promise.all([drawMine(), drawOthers()]);
    draw();
    return h('div', {}, head('Private network', 'An encrypted network (WireGuard) between computers that meet over the internet. In one building it is not needed.', action('Refresh', draw)),
        mine, h('section', { class: 'section' }, h('h3', {}, 'Computers that connect to this one'), others));
};
