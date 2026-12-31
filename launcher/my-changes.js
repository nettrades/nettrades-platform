// =============================================================================
// FILE: launcher/my-changes.js
// PURPOSE:
//   The changes in business systems that a model proposed to somebody, and what
//   became of each (#293, src/core/routes/connected_changes.py):
//     MyChanges.panel({ call })
//   It is on the web page /keys and under "Connect apps" in the Launcher,
//   below the person's own access to these systems (connections-admin.js,
//   whose looks it shares). The image of the web pages holds a copy of this
//   file, connections-admin.css and dom.js.
//
//   It only shows. A change is allowed or not in the question that opens in the
//   chat (page/questions.js), where its fields are read first.
//
//   call(method, path, body) asks the Coordinator, as in settings-list.js. The
//   Coordinator gives a person only what was proposed to themselves. Names and
//   values come from other systems: they are set as text (h in dom.js), each in
//   a <bdi>, so that the direction of one can't rearrange what is around it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const AT_ONCE = 20;
    // [text, whether the person should look at it]
    const STATES = {
        waiting: ['Waits for your answer in the Launcher', true],
        expired: ['Not made: nobody answered in time', false],
        refused: ['Not made: you didn\'t allow it', false],
        doing: ['Is being made', false],
        done: ['Made', false],
        failed: ['Not made', false],
        unknown: ['Nobody knows whether it was made. Look in the system', true],
    };

    /** What became of a change: [text, whether the person should look at it]. */
    function outcome(change) {
        // A state that a newer Coordinator knows is shown as it calls it.
        const [text, look] = STATES[change.state] || [String(change.state), true];
        return [change.state === 'failed' && change.said ? `${text}: ${change.said}` : text, look];
    }

    /** What it is about: the record, or the name of the new one. '' when it has none. */
    function about(change) {
        if (change.record) return String(change.record.name || change.record.id);
        const name = change.fields.find((f) => f.name === 'name');
        return name ? String(name.new) : '';
    }

    /** "expected_revenue" is "Expected revenue". */
    const label = (name) => { const words = String(name).replace(/_/g, ' '); return words.charAt(0).toUpperCase() + words.slice(1); };

    const value = (v) => (v === null || v === undefined || v === '' ? h('span', { class: 'connections-empty' }, 'empty') : h('bdi', {}, String(v)));

    /** Each field, with its value before when there was a record. */
    const fields = (change) => h('table', { class: 'connections-fields' },
        h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, 'Field'), change.record && h('th', { scope: 'col' }, 'Before'), h('th', { scope: 'col' }, change.record ? 'After' : 'Value'))),
        h('tbody', {}, change.fields.map((f) => h('tr', {}, h('th', { scope: 'row' }, label(f.name)), change.record && h('td', {}, value(f.old)), h('td', {}, value(f.new))))));

    function row(change) {
        const [text, look] = outcome(change);
        const record = change.record_id || (change.record && change.record.id);
        return h('li', { 'data-change': change.change_id },
            h('strong', {}, h('bdi', {}, about(change) || change.title)), ' ', h('span', { class: look ? 'connections-look' : '' }, text),
            h('small', {}, `${change.title} · `, h('bdi', {}, change.system), record && ` · record ${record}`, ` · ${new Date(change.asked_at).toLocaleString()}`),
            h('details', {}, h('summary', {}, 'The values'), fields(change)));
    }

    function panel({ call }) {
        const status = h('p', { class: 'connections-status failed', role: 'status' });
        const list = h('ul', { class: 'connections-list' });
        const more = h('button', { type: 'button', class: 'btn btn-secondary', hidden: true, click: () => read(more.value) }, 'Show older ones');
        const box = h('section', { class: 'connections-admin my-changes card', hidden: true },
            h('h3', {}, 'Changes proposed to you'),
            h('p', { class: 'connections-hint' }, 'What the AI wanted to change in a business system, and what became of it. Only you can see the values here.'),
            list, status, more);

        /** The next ones after before, or the newest. */
        async function read(before) {
            more.disabled = true;
            const r = await call('GET', `/connected-changes?limit=${AT_ONCE}${before ? `&before=${before}` : ''}`);
            more.disabled = false;
            // A Coordinator of before has no such list, and then there is nothing to show.
            if (!r.ok && r.status === 404 && !before) { box.hidden = true; return; }
            box.hidden = false;
            if (!r.ok) {
                const why = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
                status.textContent = `Your changes can't be shown right now: ${why}`;
                return;
            }
            status.textContent = '';
            const rows = r.data.changes.map(row);
            if (before) list.append(...rows); else list.replaceChildren(...rows);
            more.value = r.data.next || '';
            more.hidden = !r.data.next;
            // Most people have none, and need no empty list.
            box.hidden = !list.children.length;
            if (before && rows.length) rows[0].querySelector('summary').focus();
        }
        box.refresh = () => read();
        return box;
    }

    const api = { about, label, outcome, panel };
    root.MyChanges = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
