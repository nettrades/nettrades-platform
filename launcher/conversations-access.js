// =============================================================================
// FILE: launcher/conversations-access.js
// PURPOSE:
//   Who may read other people's conversations (#622,
//   src/core/routes/conversation_access.py): administrators give one person the
//   right for a reason and a time, and end it; auditors see it. In the Launcher
//   under Organisation and in the Coordinator's admin console, below
//   conversations-admin.js, whose parts and looks it uses. The person reads on
//   the web page /reading (nettrades-ui). Nothing here shows what somebody
//   wrote.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const { button, covers, failure, field, finder, submit } = root.ConversationsAdmin || require('./conversations-admin');
    const PATH = '/conversation-access';
    const TIMES = [[1, '1 day'], [7, '1 week'], [14, '2 weeks'], [30, '30 days'], [90, '90 days']];

    const when = (at) => new Date(at).toLocaleString([], { dateStyle: 'long', timeStyle: 'short' });

    /** What is missing in the form, or ''. */
    function missing({ readers, people, workspaces }) {
        if (readers !== 1) return 'Choose the one person who may read.';
        return people || workspaces ? '' : 'Choose whose conversations: people, workspaces or both.';
    }

    function panel({ call }) {
        const status = h('p', { class: 'conversations-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `conversations-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const inside = h('div', {});

        /** Sends something, and shows how it is then. Returns why it was not done. */
        async function send(method, path, body, done) {
            const r = await call(method, `${PATH}${path}`, body);
            if (!r.ok) {
                const why = `Not done: ${failure(r)}`;
                say(why, true);
                return why;
            }
            draw(r.data);
            say(done);
            return '';
        }

        function giveForm(cancel) {
            const [readers, people, workspaces] = [new Map(), new Map(), new Map()];
            const reader = finder(call, 'people', readers);
            const some = (label, one) => h('details', { toggle: (e) => { if (e.target.open) one.look(); } }, h('summary', {}, label), one.el);
            const reason = h('textarea', { name: 'reason', required: true, maxlength: 2000, rows: 2 });
            const days = h('select', { name: 'days' }, TIMES.map(([n, text]) => h('option', { value: n, selected: n === 14 }, text)));
            const first = h('input', { type: 'date', name: 'first' });
            const last = h('input', { type: 'date', name: 'last' });
            const copy = h('input', { type: 'checkbox', name: 'may_download' });
            const said = h('p', { class: 'conversations-status failed', role: 'status' });
            reader.look();
            return h('form', {
                class: 'conversations-form', async submit(e) {
                    e.preventDefault();
                    said.textContent = missing({ readers: readers.size, people: people.size, workspaces: workspaces.size });
                    if (said.textContent) return;
                    const body = { reader: [...readers.keys()][0], reason: reason.value, days: Number(days.value), people: [...people.keys()], workspaces: [...workspaces.keys()], first_day: first.value || null, last_day: last.value || null, may_download: copy.checked };
                    said.textContent = await send('POST', '', body, `${[...readers.values()][0]} can read them now, on the web page “Reading”. All administrators and auditors were told.`);
                },
            },
            h('div', { class: 'conversations-field' }, h('strong', {}, 'Who may read'), reader.el),
            h('div', { class: 'conversations-field' }, h('strong', {}, 'Whose conversations'), some('Those of these people', finder(call, 'people', people)), some('Those in these workspaces', finder(call, 'workspaces', workspaces)),
                h('small', {}, 'With both, only what these people wrote in these workspaces.')),
            h('div', { class: 'conversations-days' }, field('From (optional)', first), field('To (optional)', last)),
            field('Reason', reason, 'Administrators, auditors and the person who reads see it.'),
            field('For how long', days, 'You can end it sooner.'),
            h('label', { class: 'conversations-tick' }, copy, ' May also download a copy. NETTRADES can\'t delete a copy any more.'),
            h('div', { class: 'conversations-buttons' }, submit('Allow reading'), button('Cancel', cancel)), said);
        }

        const row = (access, mayChange) => h('li', {}, h('div', { class: 'conversations-row' },
            h('span', {}, h('strong', {}, `👁 ${access.reader}`), h('small', {}, `${covers(access)}${access.may_download ? '. May download a copy' : ''}`), h('small', {}, `Reason: ${access.reason}`),
                h('small', {}, `Until ${when(access.ends_at)}, given by ${access.given_by}`)),
            mayChange && button('End now', () => send('DELETE', `/${access.access_id}`, undefined, `${access.reader} can't read them any more.`))));

        function draw(data) {
            const making = h('div', {});
            const offer = () => making.replaceChildren(button('Allow somebody to read', () => {
                making.replaceChildren(giveForm(() => { offer(); making.querySelector('button').focus(); }));
                making.querySelector('input').focus();
            }));
            if (data.may_change) offer();
            inside.replaceChildren(data.access.length ? h('ul', { class: 'conversations-list' }, data.access.map((a) => row(a, data.may_change))) : h('p', {}, 'Nobody may read them now.'), making);
        }

        async function refresh() {
            const r = await call('GET', PATH);
            if (r.ok) draw(r.data); else inside.replaceChildren(h('p', { class: 'failed' }, failure(r)), button('Try again', refresh));
        }

        const box = h('section', { class: 'conversations-admin conversations-access card' },
            h('h3', {}, 'Reading other people\'s conversations'),
            h('p', { class: 'conversations-hint' }, 'For an audit or a legal matter. Nobody can do it because of their role, also no administrator. You allow it to one person, for a reason and a time. Each time they look, it is in the record under Changes. Tell your people beforehand when this can happen: many laws ask for it.'),
            inside, status);
        box.refresh = () => { say(''); return refresh(); };
        return box;
    }

    const api = { missing, panel };
    root.ConversationsAccess = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
