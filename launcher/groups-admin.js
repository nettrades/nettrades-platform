// =============================================================================
// FILE: launcher/groups-admin.js
// PURPOSE:
//   Groups for departments (#842, src/core/routes/groups.py). A group opens
//   workspaces to everybody who is in it, and never gives a role.
//
//     GroupsAdmin.panel({ call })     the groups: who is in each and what it
//                                     opens
//     GroupsAdmin.access({ call, person, may, said, back })
//                                     one person (people-admin.js): which groups
//                                     they are in, changed in one step, and what
//                                     they can open and why. said(text) when it
//                                     was saved
//
//   The Launcher shows it in Settings when it administers a Coordinator, and the
//   Coordinator's admin console shows the same panel: its image holds a copy of
//   this file and dom.js. It looks like the people (people-admin.css).
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. The Coordinator decides what is allowed.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    /** Why it was not done, for a person. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
    }

    const names = (list) => list.map((x) => x.name || x).join(', ');

    /** What a group is, in one line. */
    function about({ people, workspaces }, max) {
        const who = people > max ? `More than ${max.toLocaleString()} people` : people === 1 ? '1 person' : `${people || 'No'} people`;
        const shown = workspaces.map((w) => (w.archived ? `${w.name} (archived)` : w.name));
        return `${who} · ${shown.length ? `opens ${names(shown)}` : 'opens nothing yet'}`;
    }

    /** Why somebody can open a workspace. */
    function why({ role, directly, groups }) {
        const from = [directly && 'added to it', groups.length && `through ${names(groups)}`].filter(Boolean).join(', and ');
        return `${from}${role === 'admin' ? '. Manages who is in it' : ''}`;
    }

    const query = (params) => {
        const text = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
        return text ? `?${text}` : '';
    };
    const button = (text, click, look = 'secondary', more = {}) => h('button', { type: 'button', class: `btn btn-${look}`, click, ...more }, text);
    const personName = (p) => (p.email && p.email !== p.name ? `${p.name} (${p.email})` : p.name);

    /** Finds something while its name is typed. ask(q) gives an answer, items(data)
     *  what is in it as [ID, name]; what is in without() is left out. */
    function finder({ label, ask, items, without, choose }) {
        const found = h('ul', {});
        let latest = 0;
        // Enter takes the first one, and doesn't send the form around it.
        const first = (e) => {
            if (e.key !== 'Enter') return;
            e.preventDefault();
            found.querySelector('button')?.click();
        };
        const input = h('input', { type: 'search', placeholder: label, 'aria-label': label, keydown: first, input: async () => {
            const mine = ++latest;
            const q = input.value.trim();
            if (!q) return found.replaceChildren();
            const r = await ask(q);
            if (mine !== latest) return undefined; // something else was typed meanwhile
            if (!r.ok) return found.replaceChildren(h('li', { class: 'failed' }, failure(r)));
            const others = items(r.data).filter(([id]) => !without().has(id));
            return found.replaceChildren(...(others.length ? others.map(([id, name]) => h('li', {}, button(name, async () => {
                await choose(id, name);
                input.value = '';
                found.replaceChildren();
                input.focus();
            }, 'secondary', { 'aria-label': `Add ${name}` }))) : [h('li', {}, 'Nothing else was found.')]));
        } });
        return h('div', {}, input, found);
    }

    // -------------------------------------------------------------------------
    // One person
    // -------------------------------------------------------------------------
    async function access({ call, person, may, said, back }) {
        const path = `/identity/people/${person.principal_id}`;
        const r = await call('GET', `${path}/access`);
        if (!r.ok) return h('div', { class: 'people-close' }, h('p', { class: 'failed' }, failure(r)), button('Go back', back));
        const { workspaces } = r.data;
        const chosen = new Map(r.data.groups.map((g) => [g.group_id, g.name]));
        const change = may && !person.disabled_at;
        const inside = h('ul', {});
        const status = h('p', { class: 'failed', role: 'status' });
        const show = () => inside.replaceChildren(...(chosen.size ? [...chosen].map(([id, name]) => h('li', { class: 'people-row' }, h('span', {}, name),
            change && button('Take out', () => { chosen.delete(id); show(); }, 'secondary', { 'aria-label': `Take out of ${name}` })))
            : [h('li', {}, 'In no group.')]));
        show();
        const send = async (e) => {
            e.preventDefault();
            const saved = await call('PUT', `${path}/groups`, { groups: [...chosen.keys()] });
            if (!saved.ok) { status.textContent = `Not saved: ${failure(saved)}`; return; }
            const open = saved.data.workspaces;
            said(`The groups of ${person.name} are saved. ${open.length ? `They can open ${names(open)}` : 'They can open no workspace'} now.`);
        };
        return h('form', { class: 'people-close', submit: send },
            h('strong', {}, `Groups of ${person.name}`), inside,
            change && finder({
                label: 'Add a group: its name', ask: (q) => call('GET', `/groups${query({ q })}`), without: () => chosen,
                items: (data) => data.groups.map((g) => [g.group_id, g.name]), choose: (id, name) => { chosen.set(id, name); show(); },
            }),
            h('strong', {}, 'What they can open now'),
            h('ul', {}, workspaces.length ? workspaces.map((w) => h('li', {}, w.name, h('small', {}, why(w)))) : h('li', {}, 'No workspace.')),
            change && h('p', { class: 'people-hint' }, 'Whoever loses a workspace loses their API keys for it too.'),
            status,
            h('div', { class: 'people-buttons' }, change && h('button', { type: 'submit', class: 'btn btn-primary' }, 'Save the groups'), button('Go back', back)));
    }

    // -------------------------------------------------------------------------
    // The groups
    // -------------------------------------------------------------------------
    function panel({ call }) {
        let q = '';
        let rights = { may_change: false, count_max: 1000 };
        let latest = 0; // the last question for the list: older answers are dropped
        let open = null; // [ID, 'people' or 'workspaces'] of the group that is shown

        const status = h('p', { class: 'people-status', role: 'status' });
        const making = h('div', {});
        const list = h('ul', { class: 'people-list' });
        const more = h('div', {});
        const say = (text, bad = false) => {
            status.className = `people-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };

        /** Does something, then shows the list as it is now. */
        async function change(method, path, body, done) {
            const r = await call(method, path, body);
            if (r.ok) await groups();
            say(r.ok ? done : `Not done: ${failure(r)}`, !r.ok);
            return r.ok;
        }

        function nameForm(name, label, send, cancel) {
            const input = h('input', { type: 'text', maxlength: 200, required: true, value: name, placeholder: 'For example: Accounts', 'aria-label': 'Name of the group' });
            return h('form', { class: 'people-buttons', submit: async (e) => { e.preventDefault(); if (await send(input.value.trim())) input.value = ''; } },
                input, h('button', { type: 'submit', class: 'btn btn-primary' }, label), cancel && button('Cancel', cancel));
        }

        // ─── What it opens ───
        function workspacesOf(g) {
            const path = `/groups/${g.group_id}/workspaces`;
            const has = new Set(g.workspaces.map((w) => w.workspace_id));
            return h('div', { class: 'people-close' },
                h('ul', {}, g.workspaces.length ? g.workspaces.map((w) => h('li', { class: 'people-row' },
                    h('span', {}, w.name, w.archived && h('small', {}, 'Archived: nobody gets in until it is back')),
                    rights.may_change && button('Take away', () => change('DELETE', `${path}/${w.workspace_id}`, undefined, `${g.name} doesn't open ${w.name} any more.`), 'secondary', { 'aria-label': `Take ${w.name} away from ${g.name}` })))
                    : h('li', {}, 'It opens nothing yet.')),
                rights.may_change && finder({
                    label: 'Open a workspace: its name', ask: (text) => call('GET', `/workspaces${query({ q: text })}`), without: () => has,
                    items: (data) => data.workspaces.map((w) => [w.workspace_id, w.name]),
                    choose: (id, name) => change('PUT', `${path}/${id}`, undefined, `Everybody in ${g.name} is a member of ${name} now.`),
                }));
        }

        // ─── Who is in it ───
        function peopleOf(g) {
            const inside = h('ul', {});
            const next = h('div', {});
            /** A person's groups are kept as one list, so this group is put into it, or taken out. */
            const put = async (id, name, isIn) => {
                const now = await call('GET', `/identity/people/${id}/access`);
                if (!now.ok) { say(`Not done: ${failure(now)}`, true); return; }
                const others = now.data.groups.map((x) => x.group_id).filter((x) => x !== g.group_id);
                await change('PUT', `/identity/people/${id}/groups`, { groups: isIn ? [...others, g.group_id] : others }, isIn ? `${name} is in ${g.name} now.` : `${name} is no longer in ${g.name}.`);
            };
            async function show(after) {
                const r = await call('GET', `/groups/${g.group_id}/people${query({ after })}`);
                if (!r.ok) return inside.replaceChildren(h('li', { class: 'failed' }, failure(r)));
                if (!after) inside.replaceChildren();
                inside.append(...r.data.people.map((p) => h('li', { class: 'people-row' }, h('span', {}, personName(p)),
                    rights.may_change && button('Take out', () => put(p.principal_id, p.name, false), 'secondary', { 'aria-label': `Take ${p.name} out of ${g.name}` }))));
                if (!after && !r.data.people.length) inside.append(h('li', {}, 'Nobody yet.'));
                return next.replaceChildren(r.data.next ? button('Show more', () => show(r.data.next)) : '');
            }
            show();
            return h('div', { class: 'people-close' },
                rights.may_change && finder({
                    label: 'Add somebody: name or e-mail address', ask: (text) => call('GET', `/identity/people${query({ q: text })}`), without: () => new Set(),
                    items: (data) => data.people.map((p) => [p.principal_id, personName(p)]), choose: (id, name) => put(id, name, true),
                }), inside, next);
        }

        function row(g) {
            const el = h('li', {});
            const path = `/groups/${g.group_id}`;
            const part = (what, text) => {
                const isOpen = open && open[0] === g.group_id && open[1] === what;
                return button(text, () => { open = isOpen ? null : [g.group_id, what]; say(''); return groups(); }, 'secondary', { 'aria-expanded': String(Boolean(isOpen)), 'aria-label': `${text} of ${g.name}` });
            };
            const show = () => el.replaceChildren(
                h('div', { class: 'people-row' },
                    h('span', {}, h('strong', {}, g.name), h('small', {}, about(g, rights.count_max))),
                    h('span', { class: 'people-buttons' }, part('people', 'People'), part('workspaces', 'Workspaces'),
                        rights.may_change && [
                            button('Rename', () => { el.replaceChildren(nameForm(g.name, 'Save', (to) => change('PUT', path, { name: to }, 'Saved.'), show)); el.querySelector('input').focus(); }, 'secondary', { 'aria-label': `Rename ${g.name}` }),
                            button('Delete', () => {
                                el.append(h('div', { class: 'people-close' }, h('p', {}, h('strong', {}, `Delete ${g.name}?`), ' Its people can no longer open what only this group opened, and their API keys for it stop for good. The workspaces and what is in them stay.'),
                                    h('div', { class: 'people-buttons' }, button('Go back', show), button('Delete the group', () => change('DELETE', path, undefined, `${g.name} is deleted.`), 'danger'))));
                                el.querySelector('.people-close button').focus();
                            }, 'secondary', { 'aria-label': `Delete ${g.name}` }),
                        ])),
                open && open[0] === g.group_id ? (open[1] === 'people' ? peopleOf(g) : workspacesOf(g)) : '');
            show();
            return el;
        }

        async function groups(after) {
            const mine = ++latest;
            const r = await call('GET', `/groups${query({ q, after })}`);
            if (mine !== latest) return;
            if (!r.ok) {
                more.replaceChildren(button('Try again', () => box.refresh()));
                list.replaceChildren(h('li', { class: 'failed' }, failure(r)));
                return;
            }
            const could = rights.may_change;
            rights = r.data;
            if (could !== rights.may_change) {
                making.replaceChildren(rights.may_change ? nameForm('', 'Make a group', (name) => change('POST', '/groups', { name }, `${name} is there. Now choose its people and what it opens.`)) : '');
            }
            if (!after) list.replaceChildren();
            list.append(...r.data.groups.map(row));
            if (!after && !r.data.groups.length) list.append(h('li', {}, q ? 'No group has this name.' : 'There are none yet.'));
            more.replaceChildren(r.data.next ? button('Show more', () => groups(r.data.next)) : '');
        }

        const box = h('section', { class: 'people-admin groups-admin card' },
            h('h3', {}, 'Groups for departments'),
            h('p', { class: 'people-hint' }, 'A group opens workspaces to everybody who is in it. When somebody changes department, change their group, and everything follows. A group never gives a role.'),
            making, status,
            h('div', { class: 'people-buttons people-search' }, h('input', { type: 'search', placeholder: 'Find a group', 'aria-label': 'Find a group', input: (e) => { q = e.target.value.trim(); groups(); } })),
            list, more);
        box.refresh = async () => { say(''); await groups(); };
        return box;
    }

    const api = { about, access, panel, why };
    root.GroupsAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
