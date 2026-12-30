// =============================================================================
// FILE: launcher/test-e2e/wireguard-stand-in.js
// PURPOSE:
//   A stand-in for src/core/routes/wireguard.py and the server's program behind
//   it, for the screens' tests: a laptop that is connected, a NODE that never
//   was. come() is the server's visit. mark is put into every text that comes
//   from elsewhere.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function wireguardStandIn(mark = '') {
    const asked = []; // every change: [method, path, body]
    const id = (n) => `wgp_${String(n).padStart(26, '0')}`;
    const peer = (n, name, more) => ({ peer_id: id(n), name, address: `10.10.10.${n}`, belongs_to: `Ada ${mark}`, is_node: false, state: 'on', seen: null, created_at: '2026-12-20T10:00:00Z', ...more });
    const network = { subnet: '10.10.10.0/24', server_address: '10.10.10.1', server_public_key: `${'S'.repeat(42)}A=`, endpoint: 'coordinator.example:51821' };
    const second = { on: false, running: false, why: null, count: 0, subnet: '10.100.0.0/16', server_address: '10.100.0.1', server_public_key: null, endpoint: 'coordinator.example:51820' };
    const now = {
        ...network, computers: second, may_switch: true, reported_at: new Date().toISOString(), silent: false, why: null, running: true, leaving: 0, by_hand: 1, may_change: true,
        peers: [peer(2, `Laptop ${mark}`, { seen: new Date().toISOString() }), peer(3, 'Workshop', { is_node: true, belongs_to: 'nk-workshop' })],
    };
    const owners = [{ principal_id: `prn_${'0'.repeat(26)}`, name: `Mia ${mark}`, about: 'mia@example.org' }, { node_key: 'nk-1', name: 'office-pc', about: 'https://10.0.0.7:8443' }];
    function answer(method, address, body) {
        const { pathname, searchParams } = new URL(address, 'http://stand-in');
        const sent = body ? JSON.parse(body) : null;
        if (method !== 'GET') asked.push([method, pathname, sent]);
        if (method === 'DELETE') {
            now.peers = now.peers.filter((p) => !pathname.endsWith(p.peer_id));
            now.leaving += 1;
            return [{ revoked: true }];
        }
        if (method === 'PUT') {
            second.on = sent.value === 1;
            return [{ settings: [] }];
        }
        if (method === 'POST') {
            const inside = sent.network === 'computers';
            const made = peer(4, sent.name, { state: 'waits', is_node: Boolean(sent.node_key), network: sent.network, ...(inside ? { address: '10.100.0.2' } : {}) });
            now.peers = [made, ...now.peers];
            second.count += inside ? 1 : 0;
            return [{ ...made, server: inside ? second : network }, 201];
        }
        const q = (searchParams.get('q') || '').toLowerCase();
        if (pathname.endsWith('/owners')) return [{ owners: owners.filter((o) => o.name.toLowerCase().includes(q)) }];
        const peers = now.peers.filter((p) => `${p.name} ${p.belongs_to}`.toLowerCase().includes(q));
        return [{ ...now, peers, count: peers.length }];
    }
    /** The server comes, and does what the list says. */
    function come() {
        now.leaving = 0;
        second.running = second.on;
        second.server_public_key = second.on ? `${'C'.repeat(42)}A=` : null;
        for (const p of now.peers) if (p.state === 'waits') p.state = 'on';
    }
    return { answer, asked, come, now };
};
