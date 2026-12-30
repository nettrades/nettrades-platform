// =============================================================================
// FILE: launcher/egress-view.js
// PURPOSE:
//   What has left the organisation's own computers (#623,
//   src/core/routes/egress.py): where to, what for, how often and how much. It
//   stands below the operational mode, which decides what may leave, in the
//   Launcher and in the Coordinator's admin console. The image of the web pages
//   holds a copy of this file; it looks like usage-view.css says.
//
//   It asks the Coordinator through call(method, path, body). exportAt is the
//   address of the file with every day, where the page can open one. There is no
//   person in the answers, and nothing of what was sent.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const PERIODS = [[7, '7 days'], [30, '30 days'], [90, '90 days'], [365, 'A year']];

    // What the Coordinator calls the purposes. Every other one is a question to a business system, such as "crm.leads.search".
    const PURPOSES = {
        inference: 'Questions to an AI model',
        'engine.models': 'Asking which models an engine has',
        'engine.test': 'Trying an AI engine',
        'connection.test': 'Trying a connection',
        'mail.test': 'A test message',
        'mail.send': 'Notifications by e-mail',
    };
    const CLASSES = {
        network: 'only for your own computers',
        organisation: 'for your organisation',
        'confidential-provider': 'for providers with confidential computing',
        'trusted-provider': 'for providers you trust',
        shareable: 'may be shared',
    };

    const whole = (n) => n.toLocaleString();
    function size(bytes) {
        const units = ['B', 'kB', 'MB', 'GB', 'TB'];
        let n = 0;
        let left = bytes;
        while (left >= 1000 && n < units.length - 1) { left /= 1000; n += 1; }
        return `${left.toLocaleString(undefined, { maximumFractionDigits: left < 10 && n ? 1 : 0 })} ${units[n]}`;
    }

    const purpose = (name) => (Object.hasOwn(PURPOSES, name) ? PURPOSES[name] : `Asking a business system (${name})`);

    /** The answer in one sentence: { text, good }. */
    function verdict({ outside, mode, days }) {
        const time = days === 1 ? 'today' : `in the last ${whole(days)} days`;
        if (!outside) return { good: true, text: `The Coordinator has sent nothing outside your organisation ${time}.` };
        const times = outside === 1 ? 'One request has' : `${whole(outside)} requests have`;
        const now = mode.allows.external ? '' : ` That was before the mode was ${mode.name}, which lets nothing out.`;
        return { good: false, text: `${times} left your organisation ${time}.${now}` };
    }

    const table = (heads, rows) => h('div', { class: 'usage-table' }, h('table', { class: 'data-table' },
        h('thead', {}, h('tr', {}, heads.map((x) => h('th', { scope: 'col' }, x)))),
        h('tbody', {}, rows.map((row) => h('tr', {}, row.map((x) => h('td', {}, x)))))));

    const targets = (rows) => table(['Where to', 'What for', 'Data', 'Requests', 'Failed', 'Sent', 'Received', 'Last on'],
        rows.map((r) => [r.destination, purpose(r.purpose), CLASSES[r.data_class] || r.data_class || '–', whole(r.requests), r.failed ? whole(r.failed) : '–',
            r.bytes_sent ? size(r.bytes_sent) : '–', r.bytes_received ? size(r.bytes_received) : '–',
            new Date(`${r.last_day}T00:00:00Z`).toLocaleDateString(undefined, { timeZone: 'UTC' })]));

    function panel({ call, exportAt }) {
        let days = 30;
        let latest = 0;
        const inside = h('div', { role: 'status' }, 'Looking…');

        async function show() {
            const now = ++latest;
            const r = await call('GET', `/egress?days=${days}`);
            if (now !== latest) return; // another time was chosen meanwhile
            if (!r.ok) {
                const why = (r.data && r.data.detail) || r.error;
                inside.replaceChildren(h('p', { class: 'failed' }, typeof why === 'string' ? why : 'the Coordinator gave no answer'),
                    h('button', { type: 'button', class: 'btn btn-secondary', click: show }, 'Try again'));
                return;
            }
            const said = verdict(r.data);
            const outside = r.data.targets.filter((t) => t.place === 'outside');
            const own = r.data.targets.filter((t) => t.place === 'own');
            inside.replaceChildren(
                h('p', { class: `egress-verdict ${said.good ? 'good' : 'left'}` }, said.text),
                ...(outside.length ? [targets(outside)] : []),
                ...(own.length ? [h('h4', {}, 'Your own business systems'), h('p', { class: 'usage-hint' }, 'An administrator has said that these are on your organisation’s own computers. They may be asked in every mode.'), targets(own)] : []),
                ...(r.data.more > 0 ? [h('p', { class: 'usage-hint' }, `${whole(r.data.more)} more are in the file.`)] : []),
                ...(exportAt ? [h('p', {}, h('a', { class: 'btn btn-secondary', href: `${exportAt}?days=${days}`, download: '' }, 'Save every day as a file (CSV)'))]
                    : [h('p', { class: 'usage-hint' }, 'The web interface of the Coordinator has every day as a file.')]));
        }

        const period = h('select', { 'aria-label': 'Time', change: (e) => { days = Number(e.target.value); show(); } }, PERIODS.map(([n, text]) => h('option', { value: n, selected: n === days }, text)));
        const box = h('section', { class: 'egress-view card' },
            h('div', { class: 'usage-head' }, h('h3', {}, 'What has left your organisation'), h('label', {}, 'The last ', period)),
            h('p', { class: 'usage-hint' }, 'The Coordinator writes down each request to a place outside your computers before it is sent. It keeps neither what was in it, nor shows who asked. Downloads of models, updates and backups are made by programs on the server and are not in this list yet. A day here is a day in UTC.'),
            inside);
        box.refresh = show;
        return box;
    }

    const api = { panel, purpose, size, verdict };
    root.EgressView = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
