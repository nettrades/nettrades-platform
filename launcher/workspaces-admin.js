// =============================================================================
// FILE: launcher/workspaces-admin.js
// PURPOSE:
//   The workspaces and who is in them (#272, src/core/routes/workspaces.py).
//   An administrator of the organisation sees it in the Launcher's Settings
//   and in the Coordinator's admin console, and makes, renames and archives
//   workspaces. The administrator of one workspace sees it on the web page
//   /workspaces, with that workspace only. The image of the web pages holds a
//   copy of this file, workspaces-admin.css and dom.js.
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. The Coordinator decides what is allowed; its answer
//   also says what the caller may do, so that no button is there in vain.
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

    /** How many people are in it. The Coordinator counts up to a limit. */
    function people(count, max) {
        if (count > max) return `more than ${max.toLocaleString()} people`;
        return count === 1 ? '1 person' : `${count || 'no'} people`;
    }

    const query = (params) => {
        const text = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
        return text ? `?${text}` : '';
    };
    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);
    const shown = (p) => (p.email && p.email !== p.name ? `${p.name} (${p.email})` : p.name);

    function panel({ call }) {
        const filter = { q: '', archived: '' };
        let rights = {}; // what the caller may do, from the last answer
        let latest = 0; // the last question for the list: older answers are dropped
        let open = null; // the ID of the workspace whose people are shown

        const status = h('p', { class: 'workspaces-status', role: 'status' });
        const making = h('div', {});
        const list = h('ul', { class: 'workspaces-list' });
        const more = h('div', {});
        const say = (text, bad = false) => {
            status.className = `workspaces-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };

        /** Does something, then calls after(). Says what became of it. */
        async function change(method, path, body, done, after) {
            const r = await call(method, path, body);
            if (r.ok) await after(r.data);
            say(r.ok ? done : `Not done: ${failure(r)}`, !r.ok);
            return r.ok;
        }

        function nameForm(name, label, send, cancel) {
            const input = h('input', { type: 'text', maxlength: 200, required: true, value: name, placeholder: 'For example: Research', 'aria-label': 'Name of the workspace' });
            return h('form', { class: 'workspaces-buttons', submit: async (e) => { e.preventDefault(); if (await send(input.value.trim())) input.value = ''; } },
                input, h('button', { type: 'submit', class: 'btn btn-primary' }, label), cancel && button('Cancel', cancel));
        }

        // ─── Who is in one ───
        function members(ws) {
            const path = `/workspaces/${ws.workspace_id}`;
            const may = rights.may_change || rights.administers.includes(ws.workspace_id);
            const inside = h('ul', {});
            const next = h('div', {});
            let looked = 0;

            async function show(after) {
                const r = await call('GET', `${path}/members${query({ after })}`);
                if (!r.ok) return inside.replaceChildren(h('li', { class: 'failed' }, failure(r)));
                if (!after) inside.replaceChildren();
                inside.append(...r.data.members.map(member));
                if (!after && !r.data.members.length) inside.append(h('li', {}, 'Nobody yet.'));
                return next.replaceChildren(r.data.next ? button('Show more', () => show(r.data.next)) : '');
            }
            const set = (p, role, done) => change('PUT', `${path}/members/${p.principal_id}`, { role }, done, () => show());

            function member(p) {
                const boss = p.workspace_role === 'admin';
                const me = p.principal_id === rights.me;
                return h('li', { class: 'workspaces-row' },
                    h('span', {}, shown(p), me && ' (you)', boss && h('small', {}, 'Manages who is in this workspace')),
                    may && h('span', { class: 'workspaces-buttons' },
                        // Somebody who manages only this one would lock themselves out.
                        (rights.may_change || !me) && [
                            boss ? button('Only a member', () => set(p, 'member', `${p.name} is a member now.`)) : button('Let them manage it', () => set(p, 'admin', `${p.name} manages this workspace now.`)),
                            button('Remove', () => change('DELETE', `${path}/members/${p.principal_id}`, undefined, `${p.name} is no longer in ${ws.name}. Their API keys for it are revoked.`, () => show())),
                        ]));
            }

            const found = h('ul', {});
            const look = async () => {
                const mine = ++looked;
                const q = input.value.trim();
                if (q.length < 2) return found.replaceChildren();
                const r = await call('GET', `${path}/candidates${query({ q })}`);
                if (mine !== looked) return; // something else was typed meanwhile
                if (!r.ok) return say(`Not found: ${failure(r)}`, true);
                const others = r.data.people.filter((p) => !p.workspace_role);
                found.replaceChildren(...(others.length ? others.map((p) => h('li', {},
                    button(shown(p), async () => {
                        if (await set(p, 'member', `${p.name} is in ${ws.name} now.`)) { input.value = ''; found.replaceChildren(); input.focus(); }
                    }))) : [h('li', {}, r.data.people.length ? 'Everybody who fits is in it already.' : 'Nobody found. A person must have signed in once.')]));
            };
            const input = h('input', { type: 'search', placeholder: 'Add somebody: name or e-mail address', 'aria-label': `Add somebody to ${ws.name}`, input: look });
            show();
            return h('div', { class: 'workspaces-people' }, may && !ws.archived_at && [input, found], inside, next);
        }

        // ─── The workspaces ───
        function row(ws) {
            const { workspace_id: id, name } = ws;
            const path = `/workspaces/${id}`;
            const el = h('li', {});
            const again = () => refresh();
            const show = () => el.replaceChildren(
                h('div', { class: 'workspaces-row' },
                    h('span', {}, h('strong', {}, name), h('small', {}, [people(ws.members, rights.count_max), ws.is_default && 'new people are in it at first', ws.memory_allowed && 'people can have a memory', ws.archived_at && `archived on ${new Date(ws.archived_at).toLocaleDateString()}`].filter(Boolean).join(' · '))),
                    h('span', { class: 'workspaces-buttons' },
                        !ws.archived_at && button(open === id ? 'Close' : 'People', () => { open = open === id ? null : id; return refresh(); }),
                        rights.may_change && (ws.archived_at
                            ? button('Bring back', () => change('POST', `${path}/restore`, undefined, `${name} is back, with everybody who was in it.`, again))
                            : [
                                // A Coordinator from before 0056 doesn't say.
                                ws.memory_allowed !== undefined && (ws.memory_allowed
                                    ? button('Stop memories', () => change('PUT', `${path}/memory`, { allowed: false }, `No memory is used in ${name} any more. What people have there stays until they delete it.`, again))
                                    : button('Allow memories', () => change('PUT', `${path}/memory`, { allowed: true }, `Everybody in ${name} can turn on a memory of their own now, in the chat. Only they see it.`, again))),
                                button('Rename', () => { el.replaceChildren(nameForm(name, 'Save', (to) => change('PUT', path, { name: to }, 'Saved.', again), show)); el.querySelector('input').focus(); }),
                                !ws.is_default && button('Archive', () => {
                                    el.append(h('div', { class: 'workspaces-people' }, h('p', {}, h('strong', {}, `Archive ${name}?`), ' Nobody gets into it then, and its API keys stop. What is in it stays, and you can bring it back.'),
                                        h('div', { class: 'workspaces-buttons' }, button('Go back', show), button('Archive it', () => change('POST', `${path}/archive`, undefined, `${name} is archived.`, again), 'danger'))));
                                    el.querySelector('.workspaces-people button').focus();
                                }),
                            ]))),
                open === id && !ws.archived_at && members(ws) || '');
            show();
            return el;
        }

        async function refresh(after) {
            const mine = ++latest;
            const r = await call('GET', `/workspaces${query({ ...filter, after })}`);
            if (mine !== latest) return; // something else was asked meanwhile
            if (!r.ok) {
                more.replaceChildren(button('Try again', () => refresh()));
                return list.replaceChildren(h('li', { class: 'failed' }, failure(r)));
            }
            const { workspaces: found, next, ...may } = r.data;
            if (may.may_change && !making.firstChild) {
                making.replaceChildren(nameForm('', 'Add workspace', (name) => change('POST', '/workspaces', { name }, `${name} is added. Now choose who is in it.`, (made) => { open = made.workspace_id; return refresh(); })));
            }
            rights = may;
            if (!after) list.replaceChildren();
            list.append(...found.map(row));
            if (!after && !found.length) list.append(h('li', {}, rights.may_change || filter.q || filter.archived ? 'No workspace found.' : 'You manage no workspace.'));
            more.replaceChildren(next ? button('Show more', () => refresh(next)) : '');
        }

        const search = h('div', { class: 'workspaces-buttons workspaces-search' },
            h('input', { type: 'search', placeholder: 'Find a workspace', 'aria-label': 'Find a workspace', input: (e) => { filter.q = e.target.value.trim(); refresh(); } }),
            h('label', {}, h('input', { type: 'checkbox', change: (e) => { filter.archived = e.target.checked ? 'true' : ''; refresh(); } }), ' Archived'));

        const box = h('section', { class: 'workspaces-admin card' },
            h('h3', {}, 'Workspaces'),
            h('p', { class: 'workspaces-hint' }, 'A workspace is for a team or a project: its files, conversations and API keys are for its members only. A small organisation needs just the one that is there.'),
            making, status, search, list, more);
        box.refresh = () => { say(''); return refresh(); };
        return box;
    }

    const api = { panel, people };
    root.WorkspacesAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
