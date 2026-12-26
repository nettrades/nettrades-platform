// =============================================================================
// FILE: launcher/usage-view.js
// PURPOSE:
//   How much the models are used (#272, src/core/routes/usage.py): requests for
//   each day, the models, workspaces and engines, and what failed. In the
//   Launcher's Settings and the Coordinator's admin console; the image of the
//   web pages holds a copy of this file, usage-view.css and dom.js.
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. There is no person in the answers.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const PERIODS = [[7, '7 days'], [30, '30 days'], [90, '90 days'], [365, 'A year']];
    const MOST_BARS = 92; // more days than this are shown by the month
    const FAILED = 20;

    /** Why it was not done, for a person. */
    function failure(r) {
        const why = (r.data && r.data.detail) || r.error;
        if (typeof why === 'string') return why;
        return Array.isArray(why) && why[0] ? why[0].msg : 'the Coordinator gave no answer';
    }

    const short = (n) => new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(n);
    const whole = (n) => n.toLocaleString();
    const seconds = (ms) => `${(ms / 1000).toLocaleString(undefined, { maximumFractionDigits: 1 })} s`;
    // The days are in UTC, wherever the reader is.
    const day = (text, how) => new Date(`${text}T00:00:00Z`).toLocaleDateString(undefined, { timeZone: 'UTC', ...how });

    /** The bars of the chart, [{ name, requests, failed }]: one for each day, also for those without a request; for a long time one for each month. */
    function bars({ days, today, by_day: found }) {
        const known = new Map(found.map((d) => [d.day, d]));
        const last = Date.parse(`${today}T00:00:00Z`);
        const all = [];
        for (let i = days - 1; i >= 0; i--) {
            const key = new Date(last - i * 86400000).toISOString().slice(0, 10);
            const { requests = 0, failed = 0 } = known.get(key) || {};
            all.push({ key, requests, failed });
        }
        if (days <= MOST_BARS) return all.map(({ key, ...sums }) => ({ name: day(key, { day: 'numeric', month: 'short' }), ...sums }));
        const months = new Map();
        for (const { key, requests, failed } of all) {
            const month = key.slice(0, 7);
            const sums = months.get(month) || { name: day(`${month}-01`, { month: 'short', year: 'numeric' }), requests: 0, failed: 0 };
            sums.requests += requests;
            sums.failed += failed;
            months.set(month, sums);
        }
        return [...months.values()];
    }

    /** The top of the scale: the next 1, 2 or 5 with zeros, so that its lines have round numbers. */
    function top(most) {
        const step = 10 ** Math.floor(Math.log10(Math.max(most, 1)));
        return [1, 2, 5, 10].map((n) => n * step).find((n) => n >= most);
    }

    const say = (bar) => `${bar.name}: ${whole(bar.requests)} ${bar.requests === 1 ? 'request' : 'requests'}${bar.failed ? `, ${whole(bar.failed)} failed` : ''}`;

    function chart(data) {
        const all = bars(data);
        const high = top(Math.max(...all.map((b) => b.requests)));
        const told = h('p', { class: 'usage-told', 'aria-hidden': 'true' });
        const quiet = () => { told.textContent = 'Point at a bar to see its numbers.'; };
        quiet();
        // The height is set from the script: the pages' policy allows no style in the HTML.
        const columns = all.map((b) => {
            const bar = h('span', { class: 'usage-bar' });
            bar.style.height = `${(b.requests / high) * 100}%`;
            return h('div', { class: 'usage-column', title: say(b), mouseenter: () => { told.textContent = say(b); }, mouseleave: quiet }, bar);
        });
        return h('figure', { class: 'usage-chart' },
            h('figcaption', {}, 'Requests', told),
            h('div', { class: 'usage-plot', role: 'img', 'aria-label': `Requests from ${all[0].name} to ${all.at(-1).name}. The table below has the numbers.` },
                h('div', { class: 'usage-scale' }, h('span', {}, short(high)), h('span', {}, high > 1 ? short(high / 2) : ''), h('span', {}, '0')),
                h('div', { class: 'usage-bars' }, columns)),
            h('div', { class: 'usage-ends' }, h('span', {}, all[0].name), h('span', {}, all.at(-1).name)),
            h('details', {}, h('summary', {}, 'As a table'),
                table(['Time', 'Requests', 'Failed'], all.filter((b) => b.requests).reverse().map((b) => [b.name, whole(b.requests), whole(b.failed)]))));
    }

    const table = (heads, rows) => h('div', { class: 'usage-table' }, h('table', { class: 'data-table' },
        h('thead', {}, h('tr', {}, heads.map((x) => h('th', { scope: 'col' }, x)))),
        h('tbody', {}, rows.map((row) => h('tr', {}, row.map((x) => h('td', {}, x)))))));

    const sums = (what, rows, name) => [h('h4', {}, what), table([what.replace(/s$/, ''), 'Requests', 'Failed', 'Tokens read', 'Tokens written', 'Average time'],
        rows.map((r) => [name(r), whole(r.requests), r.failed ? whole(r.failed) : '–', short(r.prompt_tokens), short(r.completion_tokens), r.average_ms ? seconds(r.average_ms) : '–']))];

    /** What became of one request, in words. */
    function outcome(r) {
        return { ok: 'Answered', interrupted: 'Stopped by the person, or the connection was lost', engine_error: 'The engine failed', no_placement: 'Nothing could answer' }[r.status] || r.status;
    }

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);

    function panel({ call }) {
        let days = 30;
        let latest = 0;
        const numbers = h('div', {});
        const failed = h('div', {});
        const more = h('div', {});
        const found = h('div', { role: 'status' });

        const line = (r) => [new Date(r.created_at).toLocaleString(), outcome(r), r.served_model || r.model || '–', r.engine || '–', r.workspace_name || '–', seconds(r.duration_ms), h('code', {}, r.request_id)];
        const lines = (rows) => table(['Time', 'What happened', 'Model', 'Engine', 'Workspace', 'After', 'ID'], rows.map(line));

        async function show() {
            const now = ++latest;
            const r = await call('GET', `/usage?days=${days}`);
            if (now !== latest) return; // another time was chosen meanwhile
            if (!r.ok) {
                numbers.replaceChildren(h('p', { class: 'failed' }, failure(r)), button('Try again', show));
                return;
            }
            const { total } = r.data;
            if (!total) {
                numbers.replaceChildren(h('p', {}, 'Nobody has asked a model in this time.'));
                return;
            }
            const tile = (name, value, title) => h('div', { title }, h('strong', {}, value), h('span', {}, name));
            numbers.replaceChildren(
                h('div', { class: 'usage-tiles' },
                    tile('Requests', short(total.requests), whole(total.requests)),
                    tile('Failed', total.failed ? `${short(total.failed)} (${(total.failed / total.requests).toLocaleString(undefined, { style: 'percent', maximumFractionDigits: 1 })})` : 'none', whole(total.failed)),
                    tile('Tokens written', short(total.completion_tokens), whole(total.completion_tokens)),
                    tile('Average time', total.average_ms ? seconds(total.average_ms) : '–')),
                chart(r.data),
                ...sums('Models', r.data.models, (x) => x.model || 'No model answered'),
                ...sums('Workspaces', r.data.workspaces, (x) => (x.workspace_id ? x.name || x.workspace_id : 'The service key')),
                ...sums('Engines', r.data.engines, (x) => ({ '': 'None', NODEs: 'Your NODEs', CLUSTER: 'The cluster' }[x.engine] || x.engine)));
        }

        async function showFailed(before) {
            const query = new URLSearchParams({ limit: FAILED, ...(before && { before }) });
            const r = await call('GET', `/usage/requests?${query}`);
            if (!before) failed.replaceChildren();
            if (!r.ok) {
                more.replaceChildren(h('p', { class: 'failed' }, failure(r)));
                return;
            }
            const rows = r.data.requests;
            if (rows.length) failed.append(lines(rows));
            else if (!before) failed.append(h('p', {}, 'None.'));
            more.replaceChildren(rows.length === FAILED ? button('Show older', () => showFailed(rows.at(-1).created_at)) : '');
        }

        const id = h('input', { type: 'text', required: true, maxlength: 60, placeholder: 'req_…', 'aria-label': 'ID of a request' });
        const find = h('form', {
            class: 'usage-buttons', submit: async (e) => {
                e.preventDefault();
                const r = await call('GET', `/usage/requests?${new URLSearchParams({ request_id: id.value.trim() })}`);
                found.replaceChildren(!r.ok ? h('p', { class: 'failed' }, failure(r)) : r.data.requests.length ? lines(r.data.requests) : h('p', {}, 'There is no request with this ID, or it is too long ago.'));
            },
        }, id, h('button', { type: 'submit', class: 'btn btn-secondary' }, 'Find'));

        const period = h('select', { 'aria-label': 'Time', change: (e) => { days = Number(e.target.value); show(); } }, PERIODS.map(([n, text]) => h('option', { value: n, selected: n === days }, text)));
        const box = h('section', { class: 'usage-view card' },
            h('div', { class: 'usage-head' }, h('h3', {}, 'How much the models are used'), h('label', {}, 'The last ', period)),
            h('p', { class: 'usage-hint' }, 'It doesn\'t show who asked, or what. A day here is a day in UTC.'),
            numbers,
            h('h4', {}, 'What failed last'), failed, more,
            h('h4', {}, 'Find a request'), h('p', { class: 'usage-hint' }, 'A program gets the ID of its request in the header X-Request-Id.'), find, found);
        box.refresh = () => Promise.all([show(), showFailed()]);
        return box;
    }

    const api = { bars, outcome, panel, top };
    root.UsageView = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
