// =============================================================================
// FILE: launcher/page/computers.js
// PURPOSE:
//   The computers of a Coordinator: this one, and those that joined it
//   (platform-nodes.js), with their graphics cards. And where the last answers
//   came from: the router's decisions, and what it may do when the usual
//   computers can't answer.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, views, state, head, chip, action, empty, problem, meter, gigabytes, timeAgo, ask, reason, switchTab, ModelsView */

// ─── Computers ───────────────────────────────────────────────────────────────

const NODE_STATES = {
    online: ['Online', 'good'],
    draining: ['Finishing its work', 'warn'],
    waiting: ['Joined, not heard from yet', 'warn'],
    offline: ['Offline', 'bad'],
};
const cards = (n) => `${n} graphics card${n === 1 ? '' : 's'}`;

views.nodes = function () {
    const here = h('div', { id: 'local-gpus-section' });
    const others = h('div', { id: 'node-gpus-section' }, h('p', { class: 'muted' }, 'Looking…'));
    async function draw() {
        const r = await ask('getPlatformGPUs');
        const { local, nodes = [], errors = [reason(r)] } = r.success ? r.data : {};
        fill(here, local && h('div', { class: 'rows' }, h('div', { class: 'row' },
            h('div', { class: 'row-what' }, h('strong', {}, 'This computer'),
                h('p', {}, local.length ? `${cards(local.length)}, ${gigabytes(local.reduce((sum, g) => sum + g.memory_mb, 0))}` : 'No graphics card was found. Models run on its processor.')),
            local.map((g) => chip(`${g.model}, ${gigabytes(g.memory_mb)}`)))));
        if (errors.length) {
            // Without an answer nobody knows how many there are.
            fill(others, ...errors.map((e) => h('p', { class: 'note warn' }, e)), webInstead());
            return;
        }
        if (!nodes.length) {
            fill(others, empty('computers', 'No other computer has joined yet', 'Computers with a graphics card can answer together with this one. Make a token here, and use it once on the computer that should join.',
                action('Add a computer', () => switchTab('tokens'), 'btn-primary')));
            return;
        }
        fill(others, h('h3', {}, `${nodes.length} computer${nodes.length === 1 ? '' : 's'} of the Coordinator`), h('div', { class: 'rows' }, nodes.map((n) => {
            const [word, kind] = NODE_STATES[n.status] || NODE_STATES.offline;
            return h('div', { class: 'row node-row' },
                h('div', { class: 'row-what' }, h('strong', {}, n.hostname), h('p', {}, [n.role, ...n.addresses].join(' · ')),
                    h('p', {}, [`${cards(n.gpu_count)}, ${gigabytes(n.vram_mb)}`, n.last_seen && `heard from ${timeAgo(n.last_seen)}`].filter(Boolean).join(' · '))),
                n.utilisation.length > 0 && h('div', { class: 'node-use' }, n.utilisation.map((u) => h('div', { class: 'gpu' },
                    h('span', { class: 'muted' }, `Card ${u.index}`), h('span', { class: 'muted' }, `${u.percent}%`), meter(u.percent, `Card ${u.index} of ${n.hostname}, in use`)))),
                chip(word, kind));
        })));
    }
    draw();
    return h('div', { class: 'stack' }, head('Computers', 'This computer, and those that answer together with it.', action('Refresh', draw, '', { id: 'btn-gpus-refresh' }), action('Add a computer', () => switchTab('tokens'), 'btn-primary')),
        here, h('div', { class: 'section' }, others));
};

/** For what this Launcher can't do because it doesn't look after a Coordinator. */
function webInstead() {
    return h('div', { class: 'note' }, h('p', {}, 'A Coordinator can be looked after in its web interface, under Administration, from every computer.'),
        h('div', { class: 'buttons' }, action('Open the web interface', async () => window.api.openExternal(`${String(await window.api.getServerUrl()).replace(/\/+$/, '')}/admin`)),
            action('Coordinator address', () => switchTab('connection'))));
}

// ─── Where answers come from ─────────────────────────────────────────────────

// The names of the router's places and events (src/core/supervisor.py), for people.
const TRACKS = {
    dynamo: ['The data centre', 'good'], rpc: ['The cluster', 'good'], local: ['The engine of the Coordinator', 'good'], remote: ['Another Coordinator', 'info'],
    remote_marketplace: ['The GPU marketplace', 'warn'], remote_external: ['An outside AI service', 'bad'], cluster_recovering: ['Nowhere: the cluster is recovering', 'bad'],
};
const EVENTS = {
    selected: 'Chosen', pinned: 'Stayed with the same computers', preflight_ok: 'Checked: it answers', preflight_fail: 'Checked: no answer',
    failover_tier2: 'Changed to the data centre', failover_tier3: 'Changed to a smaller cluster', failover_tier4: 'Changed to the marketplace',
    failover_tier5: 'Changed to an outside service', failover_tier6: 'Refused: no other place is allowed',
};

views.routing = function () {
    const now = h('div', {}, h('p', { class: 'muted' }, 'Looking…'));
    async function draw() {
        const [track, cluster, events] = await Promise.all([ask('getActiveTrack'), ask('getClusterState'), ask('getRoutingEvents', 100)]);
        if (!track.success) { fill(now, problem('The decisions can’t be shown', reason(track), draw), webInstead()); return; }
        const [place, kind] = TRACKS[track.track] || [track.track || 'Nothing was asked yet', ''];
        const c = (cluster.success && cluster.data) || {};
        const may = [
            ['A spare computer', true, 'When one is ready, it takes over by itself.'],
            ['The data centre', c.allow_dynamo_fallback, 'Your own servers with large graphics cards.'],
            ['A smaller cluster', c.allow_rpc_partial_fallback, 'The computers that are left go on without the missing one.'],
            ['The GPU marketplace', c.allow_marketplace_fallback, 'Rented computers with the same model.'],
            ['An outside AI service', c.allow_external_api_fallback, 'The question leaves your organisation.'],
        ];
        const list = [...(events.events || [])].reverse();
        fill(now,
            h('section', { class: 'card', id: 'routing-active' }, h('div', { class: 'card-head' }, h('h3', {}, 'The last answer came from'), track.event && h('span', { class: 'muted' }, timeAgo(track.event.ts))), chip(place, kind),
                track.event && track.event.detail && h('p', { class: 'muted' }, track.event.detail)),
            h('section', { class: 'section', id: 'routing-policy' }, h('h3', {}, 'When the usual computers can’t answer'), h('div', { class: 'rows' }, may.map(([name, on, about]) => h('div', { class: 'row' },
                h('div', { class: 'row-what' }, h('strong', {}, name), h('p', {}, about)), chip(on ? 'Allowed' : 'Not allowed', on ? 'good' : '')))),
            h('p', { class: 'muted' }, 'If nothing else is allowed, the question is refused and says so. It never goes anywhere else in silence.')),
            h('section', { class: 'section', id: 'routing-events' }, h('h3', {}, 'The last decisions'), list.length
                ? h('div', { class: 'card table-box' }, h('table', { class: 'table events' }, h('thead', {}, h('tr', {}, ['When', 'What', 'Where', 'Why'].map((t) => h('th', {}, t)))),
                    h('tbody', {}, list.map((e) => h('tr', {}, h('td', { title: e.ts }, timeAgo(e.ts)), h('td', {}, EVENTS[e.event] || e.event), h('td', {}, (TRACKS[e.track] || [e.track])[0]), h('td', { class: 'muted' }, e.detail))))))
                : h('p', { class: 'muted' }, 'None yet. They appear with the first question to the Coordinator.')));
    }
    draw();
    return h('div', {}, head('Where answers come from', 'The Coordinator sends each question to the computers that suit it best.', action('Refresh', draw)), now);
};
