// =============================================================================
// FILE: launcher/wireguard-admin.js
// PURPOSE:
//   The private network of the Coordinator's server (#626,
//   src/core/wireguard_peers.py): the devices and NODEs that may connect over
//   WireGuard, when the server heard from each, add one and remove one. For the
//   Launcher (Organisation) and the Coordinator's admin console:
//     WireGuardAdmin.panel({ call })
//   A new device needs a key pair. This page makes it in the window and sends
//   only the public half: the private one is in the settings that are shown
//   once, and nowhere else. A program on the server applies the list within a
//   minute, so the page looks again until it is done. It looks as the
//   connections do (connections-admin.css). The image of the web pages holds a
//   copy of this file and dom.js.
//   NODEs and GPU workers can have a second network of their own. An
//   administrator switches it on and off here.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const LOOK_AGAIN = 5000; // ms, while the server is waited for
    // A page that nobody uses stops asking, so the person is signed out in time.
    const LOOK_FOR = 15 * 60 * 1000;
    // WireGuard shakes hands again every two minutes while something is sent.
    const CONNECTED = 3 * 60 * 1000;
    const TIMER = 'systemctl status nettrades-wireguard-console.timer';

    // Why the server has no private network (Failed in scripts/wireguard-console.py).
    const WHY = {
        no_file: 'The private network isn\'t set up on the server. Phase 0 of the installation does it.',
        no_wireguard: 'The server\'s system has no WireGuard. Linux has it since version 5.6.',
        not_made: 'The server couldn\'t start the private network with its settings in /etc/wireguard/admin/wg0.conf.',
        port_taken: 'Another program on the server uses the UDP port of this network.',
        no_answer: 'WireGuard on the server gave an error. “journalctl -u nettrades-wireguard-console” there says which one.',
    };

    /** Why it was not done, for a person. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
    }

    const base64 = (bytes) => btoa(String.fromCharCode(...bytes));

    /** A new key pair for WireGuard: { mine, open }, or null where the browser can't make one. */
    async function keyPair(subtle = root.crypto && root.crypto.subtle) {
        try {
            const pair = await subtle.generateKey({ name: 'X25519' }, true, ['deriveBits']);
            // PKCS #8 ends with the 32 bytes of the key (RFC 8410).
            const mine = new Uint8Array(await subtle.exportKey('pkcs8', pair.privateKey)).slice(-32);
            const open = new Uint8Array(await subtle.exportKey('raw', pair.publicKey));
            return { mine: base64(mine), open: base64(open) };
        } catch {
            return null;
        }
    }

    /** The settings for the device. Only the private network goes through it, not everything that the device sends. */
    function settings({ mine, address, endpoint, node, server }) {
        return [
            '[Interface]',
            mine ? `PrivateKey = ${mine}` : '# PrivateKey: it stays on the device',
            `Address = ${address}/32`,
            '',
            '[Peer]',
            `PublicKey = ${server.server_public_key}`,
            `Endpoint = ${endpoint}`,
            `AllowedIPs = ${server.subnet}`,
            // So that the Coordinator can reach a NODE behind a router too.
            ...(node || !mine ? ['PersistentKeepalive = 25'] : []),
            '',
        ].join('\n');
    }

    /** How a device is: [text, whether to look at it]. */
    function state(peer, now = Date.now()) {
        if (peer.state === 'waits') return ['⏳ The server adds it within a minute', false];
        if (peer.state === 'off') return ['Can\'t connect: the network for computers is off', false];
        if (peer.state === 'refused') return [`⚠️ Not added: the address ${peer.address} belongs to a device that somebody added on the server itself. Remove this one and add it again.`, true];
        if (!peer.seen) return ['Never connected yet', false];
        const at = Date.parse(peer.seen);
        return [now - at < CONNECTED ? '🟢 Connected' : `Last contact: ${new Date(at).toLocaleString()}`, false];
    }

    /** What is wrong with the network as a whole, or ''. */
    function trouble(has) {
        const look = `Look at the server: “${TIMER}”.`;
        if (!has.reported_at) return `The server hasn't said anything about its private network yet. It does so within a minute after an installation or an update. If it doesn't, look at the server: “${TIMER}”.`;
        if (has.silent) return `The server doesn't say anything about its private network any more, since ${new Date(has.reported_at).toLocaleString()}. What you change here counts when it does again. ${look}`;
        return has.running ? '' : WHY[has.why] || WHY.no_answer;
    }

    /** The network for computers, in a sentence: [text, whether to look at it]. */
    function second({ on, running, why, count, subnet }) {
        const computers = count === 1 ? 'one computer' : `${count} computers`;
        if (!on) return [count ? `Off. ${count === 1 ? 'One computer has' : `${count} computers have`} an address in it and can't connect.` : 'Off.', false];
        if (why) return [why === 'not_made' ? 'The server couldn\'t start it. “journalctl -u nettrades-wireguard-console” there says why.' : WHY[why] || WHY.no_answer, true];
        return [running ? `On, with ${count ? computers : 'no computer yet'}: ${subnet}, UDP port 51820.` : '⏳ The server makes it within a minute.', false];
    }

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);
    const field = (text, input, hint) => h('label', { class: 'connections-field' }, h('span', {}, text), input, hint && h('small', {}, hint));

    /** The settings of a new device, until somebody says that they have them. */
    function shownOnce(text, name, mine, done) {
        const said = h('span', { role: 'status' });
        const file = root.URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
        const close = () => { root.URL.revokeObjectURL(file); done(); };
        return h('div', { class: 'connections-form' },
            h('strong', { tabindex: -1 }, `The settings for ${name}`),
            h('p', { class: 'connections-hint' }, mine
                ? 'They are shown only now. Whoever has them can connect, so hand them over safely. On the device, the WireGuard app reads the file (“Import tunnel from file”).'
                : 'They hold no private key: that one stays on the device.'),
            h('pre', { class: 'wireguard-settings', tabindex: 0, 'aria-label': 'Settings' }, text),
            h('div', { class: 'connections-buttons' },
                h('a', { class: 'btn btn-primary', href: file, download: 'nettrades.conf' }, 'Save the file'),
                button('Copy', async () => {
                    try { await navigator.clipboard.writeText(text); said.textContent = 'Copied.'; } catch { said.textContent = 'Not copied. Select the text instead.'; }
                }),
                button('I have them', close), said));
    }

    function panel({ call }) {
        let has = null;
        let waiting = null; // the timer, while the server is waited for
        let until = 0; // when the waiting ends
        let asking = ''; // the device that somebody is asked about
        let looked = 0;
        const inside = h('div', { class: 'backups-inside' });
        const computers = h('div', { class: 'wireguard-computers' });
        const adding = h('div', {});
        const list = h('div', {});
        const status = h('p', { class: 'connections-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const search = h('input', { type: 'search', placeholder: 'Find a device, a person or an address', 'aria-label': 'Find a device', input: () => load() });

        // ─── Add one ───
        function form() {
            let owner = null;
            let turn = 0;
            const name = h('input', { type: 'text', required: true, maxlength: 100, placeholder: 'For example: Laptop' });
            const found = h('ul', { class: 'wireguard-owners' });
            const choose = (one) => { owner = one; works.checked = has.computers.on && Boolean(one.node_key); showNetwork(); who.value = one.name; found.replaceChildren(); who.setCustomValidity(''); };
            const who = h('input', { type: 'search', required: true, autocomplete: 'off', placeholder: 'Name of a person or a NODE', input: async () => {
                owner = null;
                turn += 1;
                const mine = turn;
                const q = who.value.trim();
                if (!q) return found.replaceChildren();
                const r = await call('GET', `/api/wireguard/owners?${new URLSearchParams({ q })}`);
                if (mine !== turn) return; // something else was typed meanwhile
                const all = r.ok ? r.data.owners : [];
                found.replaceChildren(...(all.length ? all.map((one) => h('li', {}, button(`${one.node_key ? '🖥️' : '👤'} ${one.name}${one.about ? ` (${one.about})` : ''}`, () => choose(one)))) : [h('li', {}, r.ok ? 'Nobody found. A person must have signed in once, and a NODE must have joined.' : `Not found: ${failure(r)}`)]));
            } });
            const here = h('input', { type: 'radio', name: 'wireguard-key', checked: true, change: () => showKey() });
            const there = h('input', { type: 'radio', name: 'wireguard-key', change: () => showKey() });
            const key = h('input', { type: 'text', maxlength: 44, minlength: 44, spellcheck: 'false', autocomplete: 'off' });
            const keyField = field('Its public key', key, 'A NODE shows it with “sudo nettrades-node wireguard key”.');
            // Which network: a person's device, or a computer that works for the Coordinator.
            const works = h('input', { type: 'checkbox', change: () => showNetwork() });
            const showNetwork = () => { at.value = (works.checked ? has.computers.endpoint : has.endpoint) || ''; };
            const showKey = () => { keyField.hidden = here.checked; key.required = there.checked; };
            const at = h('input', { type: 'text', required: true, maxlength: 260, value: has.endpoint || '', placeholder: 'coordinator.example:51821' });
            showKey();
            const close = () => adding.replaceChildren(button('Add a device', form, 'primary'));
            const submit = async (e) => {
                e.preventDefault();
                if (!owner) { say('Choose the person or the NODE from the list under the field.', true); who.focus(); return; }
                const pair = here.checked ? await keyPair() : { mine: '', open: key.value.trim() };
                if (!pair) { say('This browser can\'t make the key. Use a newer one, or make the key on the device and choose “The device has a key already”.', true); return; }
                const { principal_id: person, node_key: node } = owner;
                const r = await call('POST', '/api/wireguard/users', { name: name.value.trim(), public_key: pair.open, network: works.checked ? 'computers' : 'people', ...(node ? { node_key: node } : { principal_id: person }) });
                if (!r.ok) { say(`Not added: ${failure(r)}`, true); return; }
                say('');
                const text = settings({ mine: pair.mine, address: r.data.address, endpoint: at.value.trim(), node: Boolean(node) || works.checked, server: r.data.server });
                adding.replaceChildren(shownOnce(text, r.data.name, pair.mine, close));
                adding.querySelector('strong').focus();
                until = Date.now() + LOOK_FOR;
                await load();
            };
            adding.replaceChildren(h('form', { class: 'connections-form', submit },
                field('Name of the device', name), field('Who uses it', who, 'For a computer that hasn\'t joined yet: the person who looks after it.'), found,
                has.computers.on && h('label', {}, works, 'It is a NODE or a GPU worker: it goes into the network for computers'),
                h('fieldset', {}, h('legend', {}, 'Its key'),
                    h('label', {}, here, 'Make one now, in this window. The Coordinator never gets the private half.'),
                    h('label', {}, there, 'The device has a key already')),
                keyField, field('Address of the server, from where the device is', at, 'A name or an IP address, and the port. That UDP port must reach the server.'),
                h('div', { class: 'connections-buttons' }, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Add it'), button('Cancel', close))));
            name.focus();
        }

        // ─── The network for computers ───
        async function turn(on) {
            const r = await call('PUT', '/settings/wireguard.computers', { value: on ? 1 : 0 });
            asking = '';
            until = Date.now() + LOOK_FOR;
            say(r.ok ? '' : `Not changed: ${failure(r)}`, !r.ok);
            adding.replaceChildren(); // its fields depend on it
            await load();
        }

        function showComputers() {
            const its = has.computers;
            if (!its) { computers.replaceChildren(); return; } // a Coordinator from before
            const [text, bad] = second(its);
            const off = () => (its.count ? ask() : turn(false));
            const ask = () => { asking = 'computers'; showComputers(); computers.querySelector('button').focus(); };
            computers.replaceChildren(
                h('strong', {}, 'A network of their own for NODEs and GPU workers'),
                h('p', { class: 'connections-hint' }, 'For computers that the Coordinator reaches over the internet, or over a network that others use too. They come into it and not into the network of the people\'s devices. In a network of your own it isn\'t needed, and answers are a little faster without it.'),
                h('p', { class: bad ? 'connections-look' : '' }, asking === 'computers' ? `Switch it off? ${its.count === 1 ? 'One computer' : `${its.count} computers`} can't connect then. They connect again when you switch it on.` : text),
                ...(!has.may_switch ? [] : [h('div', { class: 'connections-buttons' }, ...(asking === 'computers'
                    ? [button('Keep it on', () => { asking = ''; showComputers(); }), button('Switch it off', () => turn(false), 'danger')]
                    : [its.on ? button('Switch it off', off) : button('Switch it on', () => turn(true))]))]));
        }

        // ─── The devices ───
        async function remove(peer) {
            const r = await call('DELETE', `/api/wireguard/users/${peer.peer_id}`);
            asking = '';
            until = Date.now() + LOOK_FOR;
            say(r.ok ? `${peer.name} is removed.` : `Not removed: ${failure(r)}`, !r.ok);
            await load();
        }

        function row(peer) {
            if (asking === peer.peer_id) {
                return h('li', { class: 'connections-row' }, h('span', {}, h('strong', {}, `Remove ${peer.name}?`), h('small', {}, 'It can\'t connect any more, within a minute. To let it in again, add it with a new key.')),
                    h('span', { class: 'connections-buttons' }, button('Keep it', () => { asking = ''; show(); }), button('Remove it', () => remove(peer), 'danger')));
            }
            const [text, bad] = state(peer);
            return h('li', { class: 'connections-row' },
                h('span', {}, h('strong', {}, peer.name), h('small', {}, `${peer.is_node || peer.network === 'computers' ? '🖥️' : '👤'} ${peer.belongs_to} · ${peer.address}`), h('small', { class: bad ? 'connections-look' : '' }, text)),
                has.may_change && button('Remove', () => { asking = peer.peer_id; show(); [...list.querySelectorAll('button')].find((b) => b.textContent === 'Keep it').focus(); }));
        }

        function show() {
            const wrong = trouble(has);
            const more = has.count - has.peers.length;
            inside.replaceChildren(...[
                wrong && h('p', { class: 'connections-look' }, `⚠️ ${wrong}`),
                has.leaving > 0 && h('p', {}, `⏳ ${has.leaving === 1 ? 'One removed device' : `${has.leaving} removed devices`} can connect until the server comes, within a minute.`),
            ].filter(Boolean));
            list.replaceChildren(
                has.peers.length ? h('ul', { class: 'connections-list' }, has.peers.map(row)) : h('p', { class: 'connections-hint' }, search.value.trim() ? 'Nothing fits.' : 'No device yet.'),
                ...[
                    more > 0 && h('p', { class: 'connections-hint' }, `${more} more. Type a part of the name to find them.`),
                    has.by_hand > 0 && h('p', { class: 'connections-hint' }, `${has.by_hand === 1 ? 'One more device was' : `${has.by_hand} more devices were`} added on the server itself. They stay as they are, and only the server can remove them.`),
                ].filter(Boolean));
            showComputers();
            if (!has.may_change) adding.replaceChildren();
            else if (!adding.firstChild) adding.replaceChildren(button('Add a device', form, 'primary'));
        }

        async function load() {
            clearTimeout(waiting);
            looked += 1;
            const mine = looked;
            const q = search.value.trim();
            const r = await call('GET', `/api/wireguard/screen${q ? `?${new URLSearchParams({ q })}` : ''}`);
            if (mine !== looked) return;
            if (!r.ok) { inside.replaceChildren(h('p', { class: 'failed' }, failure(r))); return; }
            has = r.data;
            show();
            const its = has.computers || {};
            const busy = !has.reported_at || has.leaving || (!its.why && Boolean(its.on) !== Boolean(its.running)) || has.peers.some((p) => p.state === 'waits');
            if (busy && Date.now() < until) waiting = setTimeout(() => { if (box.offsetParent) load(); }, LOOK_AGAIN);
        }

        async function refresh() {
            until = Date.now() + LOOK_FOR;
            asking = '';
            say('');
            await load();
        }

        const box = h('section', { class: 'connections-admin wireguard-admin card' },
            h('h3', {}, 'Private network'),
            h('p', { class: 'connections-hint' }, 'WireGuard, an encrypted way to the Coordinator\'s server over the internet, for a person\'s device or a NODE. In one building it isn\'t needed.'),
            inside, adding, status, search, list, computers);
        box.refresh = refresh;
        return box;
    }

    const api = { WHY, keyPair, panel, second, settings, state, trouble };
    root.WireGuardAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
