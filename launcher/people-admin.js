// =============================================================================
// FILE: launcher/people-admin.js
// PURPOSE:
//   The people of the organisation (#272, src/core/routes/people.py): who is
//   in it and with which roles, inviting somebody, a new first password, and
//   closing an account. The Launcher shows it in Settings when it administers
//   a Coordinator, and the Coordinator's admin console shows the same panel:
//   its image holds a copy of this file, people-admin.css and dom.js.
//
//   A first password is in one answer of the Coordinator only. The panel shows
//   it until it is hidden, and keeps it nowhere.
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

    const ROLES = [
        ['member', 'Member', 'Chats with the AI and asks experts.'],
        ['reviewer', 'Reviewer', 'Like a member. For people who check the work of others.'],
        ['developer', 'Developer', 'Like a member. For people who build agents.'],
        ['operator', 'Operator', 'Keeps the computers, clusters and background jobs running.'],
        ['auditor', 'Auditor', 'Sees the settings and every change, and changes nothing.'],
        ['admin', 'Administrator', 'Changes everything here, except what concerns owners.'],
        ['owner', 'Owner', 'Changes everything, and makes other owners.'],
    ];
    const roleName = (role) => (ROLES.find(([r]) => r === role) || [role, role])[1];

    // What the Coordinator says about the account for signing in.
    const NO_PASSWORD = {
        elsewhere: "They sign in with your organisation's own sign-in, so there is no first password.",
        unavailable: 'There is no first password yet, because the sign-in service does not answer. Press “New password” when it is back.',
        not_set_up: 'There is no first password: the sign-in of this Coordinator is not set up. Run scripts/init-keycloak.sh on it, then press “New password”.',
    };

    /** Why it was not done, for a person. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
    }

    /** What to send to the person: everything they need for the first sign-in. */
    function message({ sign_in_at: at, email, first_password: password }) {
        return [at && `Sign in at: ${at}`, `E-mail: ${email}`, `First password: ${password}`, 'You choose your own password when you sign in.'].filter(Boolean).join('\n');
    }

    /** The address of a page of the list. */
    function query({ q, role, closed, after }) {
        const p = new URLSearchParams();
        if (q) p.set('q', q);
        if (role) p.set('role', role);
        if (closed) p.set('closed', 'true');
        if (after) p.set('after', after);
        const text = p.toString();
        return `/identity/people${text ? `?${text}` : ''}`;
    }

    /** What may be done with a person: an owner only by an owner. Nobody closes their own account or gets a first password for it. */
    function allowed(person, { me, may_change: may, is_owner: owner }) {
        const change = Boolean(may && (owner || !person.roles.includes('owner')));
        return { change, close: change && person.principal_id !== me };
    }

    const day = (time) => new Date(time).toLocaleDateString();
    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);

    function panel({ call }) {
        const filter = { q: '', role: '', closed: false };
        let rights = {}; // what the caller may do, from the last answer
        let latest = 0; // the last question for the list: older answers are dropped

        const secret = h('div', { class: 'people-secret', role: 'status' });
        const status = h('p', { class: 'people-status', role: 'status' });
        const inviteBox = h('div', {});
        const invited = h('div', {});
        const list = h('ul', { class: 'people-list' });
        const more = h('div', {});

        const say = (text, bad = false) => {
            status.className = `people-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };

        /** The first password, until it is hidden. */
        function showPassword(made, email) {
            if (!made.first_password) {
                secret.replaceChildren();
                return say(NO_PASSWORD[made.account] || '');
            }
            const text = message({ ...made, email });
            const copied = h('span', { role: 'status' });
            const copy = async () => {
                try {
                    await navigator.clipboard.writeText(text);
                    copied.textContent = 'Copied.';
                } catch { copied.textContent = 'Not copied. Select the text instead.'; }
            };
            say('');
            secret.replaceChildren(
                h('strong', {}, `Give this to ${email}, in person or by a way you trust. It is shown only now.`),
                h('pre', { tabindex: 0 }, text),
                h('div', { class: 'people-buttons' }, button('Copy', copy, 'primary'), button('Hide', () => secret.replaceChildren()), copied));
            secret.scrollIntoView({ block: 'nearest' });
        }

        /** Does something, then shows the lists as they are now. The answer's data, or null. */
        async function change(method, path, body, done) {
            const r = await call(method, path, body);
            if (r.ok) await box.refresh();
            say(r.ok ? done : `Not done: ${failure(r)}`, !r.ok);
            return r.ok ? r.data || {} : null;
        }

        async function newPassword(path, email) {
            const made = await change('POST', path, undefined, '');
            if (made) showPassword(made, email);
        }

        // ─── Inviting ───
        const mayGive = () => ROLES.filter(([r]) => r !== 'owner' || rights.is_owner);

        function inviteForm() {
            const email = h('input', { type: 'email', required: true, maxlength: 320, placeholder: 'E-mail address', 'aria-label': 'E-mail address of the person to invite' });
            const about = h('small', {});
            const role = h('select', { 'aria-label': 'Role', change: () => { about.textContent = ROLES.find(([r]) => r === role.value)[2]; } },
                mayGive().map(([r, name]) => h('option', { value: r }, name)));
            about.textContent = ROLES[0][2];
            const own = h('input', { type: 'checkbox' });
            const send = async (e) => {
                e.preventDefault();
                const address = email.value.trim();
                const made = await change('POST', '/identity/invitations', { email: address, role: role.value, account: !own.checked }, '');
                if (!made) return;
                showPassword(made, made.email);
                email.value = '';
            };
            return h('form', { class: 'people-invite', submit: send },
                h('div', { class: 'people-buttons' }, email, role, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Invite')),
                about,
                h('label', {}, own, " They use my organisation's own sign-in, so make no password"));
        }

        async function showInvitations() {
            const r = await call('GET', '/identity/invitations');
            if (!r.ok || !r.data.invitations.length) return invited.replaceChildren();
            return invited.replaceChildren(h('h4', {}, 'Invited, not signed in yet'),
                h('ul', { class: 'people-list' }, r.data.invitations.map((i) => h('li', {},
                    h('div', { class: 'people-row' },
                        h('span', {}, h('strong', {}, i.email), h('small', {}, `${roleName(i.role)} · until ${day(i.expires_at)}${i.invited_by_name ? ` · invited by ${i.invited_by_name}` : ''}`)),
                        rights.may_change && (i.role !== 'owner' || rights.is_owner) && h('span', { class: 'people-buttons' },
                            button('New password', () => newPassword(`/identity/invitations/${i.invitation_id}/password`, i.email)),
                            button('Withdraw', () => change('DELETE', `/identity/invitations/${i.invitation_id}`, undefined, `The invitation of ${i.email} is withdrawn.`))))))),
                r.data.next && h('p', { class: 'people-hint' }, 'There are older ones too.') || '');
        }

        // ─── The people ───
        function rolesForm(person, back) {
            const boxes = mayGive().map(([r, name, about]) => {
                const tick = h('input', { type: 'checkbox', value: r, checked: person.roles.includes(r) });
                return [tick, h('label', {}, tick, h('span', {}, name, h('small', {}, about)))];
            });
            const send = (e) => {
                e.preventDefault();
                const roles = boxes.map(([tick]) => tick).filter((t) => t.checked).map((t) => t.value);
                if (!roles.length) return say('Choose at least one role.', true);
                return change('PUT', `/identity/people/${person.principal_id}/roles`, { roles }, `The roles of ${person.name} are saved. They count from the next page they open, on the web within five minutes.`);
            };
            return h('form', { class: 'people-roles', submit: send }, boxes.map(([, label]) => label),
                h('div', { class: 'people-buttons' }, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Save'), button('Cancel', back)));
        }

        function closeForm(person, back) {
            const why = h('input', { type: 'text', maxlength: 500, placeholder: 'Why (optional)', 'aria-label': 'Why the account is closed' });
            const send = async (e) => {
                e.preventDefault();
                const r = await change('POST', `/identity/people/${person.principal_id}/disable`, { reason: why.value }, `The account of ${person.name} is closed.`);
                if (r && r.account === 'unavailable') say(`The account of ${person.name} is closed here. The sign-in service does not answer: it is told by itself, as soon as it does.`);
            };
            return h('form', { class: 'people-close', submit: send },
                h('p', {}, h('strong', {}, `Close the account of ${person.name}?`), ' They are signed out everywhere at once, and their API keys stop for good. Their files and conversations stay. You can open the account again.'),
                why, h('div', { class: 'people-buttons' }, button('Go back', back), h('button', { type: 'submit', class: 'btn btn-danger' }, 'Close the account')));
        }

        function row(person) {
            const el = h('li', {});
            const { change: may, close } = allowed(person, rights);
            const path = `/identity/people/${person.principal_id}`;
            const show = (form) => {
                const closed = person.disabled_at;
                const facts = [person.email !== person.name && person.email,
                    closed ? `Closed on ${day(closed)}${person.disabled_by_name ? ` by ${person.disabled_by_name}` : ''}: ${person.disabled_reason}`
                        : person.last_signin_at ? `Last signed in on ${day(person.last_signin_at)}` : ''].filter(Boolean).join(' · ');
                el.replaceChildren(h('div', { class: 'people-row' },
                    h('span', {}, h('strong', {}, person.name), person.principal_id === rights.me && ' (you)', ' ',
                        person.roles.map((r) => h('span', { class: 'people-role' }, roleName(r))), h('small', {}, facts)),
                    may && h('span', { class: 'people-buttons' }, closed ? button('Open again', () => change('POST', `${path}/enable`, undefined, `The account of ${person.name} is open again. Their old API keys stay revoked.`)) : [
                        button('Roles', () => open(rolesForm)),
                        close && button('New password', () => newPassword(`${path}/password`, person.email || person.name)),
                        close && button('Close account', () => open(closeForm)),
                    ])), form || '');
            };
            const open = (form) => {
                say('');
                show(form(person, () => { show(); el.querySelector('button').focus(); }));
                el.querySelector('form input').focus();
            };
            show();
            return el;
        }

        async function people(after) {
            const mine = ++latest;
            const r = await call('GET', query({ ...filter, after }));
            if (mine !== latest) return; // something else was asked meanwhile
            if (!r.ok) {
                more.replaceChildren(button('Try again', () => box.refresh()));
                return list.replaceChildren(h('li', { class: 'failed' }, failure(r)));
            }
            const { people: found, next, many, ...may } = r.data;
            const before = `${rights.is_owner}${rights.may_change}`;
            rights = may;
            if (before !== `${rights.is_owner}${rights.may_change}`) inviteBox.replaceChildren(rights.may_change ? inviteForm() : '');
            if (!after) list.replaceChildren();
            list.append(...found.map(row));
            if (!after && !found.length) list.append(h('li', {}, 'Nobody found.'));
            more.replaceChildren(many ? h('p', { class: 'people-hint' }, 'Very many people fit this. Type more of the name.') : '', next ? button('Show more', () => people(next)) : '');
        }

        const search = h('div', { class: 'people-buttons people-search' },
            h('input', { type: 'search', placeholder: 'Find by name or e-mail address', 'aria-label': 'Find a person', input: (e) => { filter.q = e.target.value.trim(); people(); } }),
            h('select', { 'aria-label': 'Only this role', change: (e) => { filter.role = e.target.value; people(); } },
                h('option', { value: '' }, 'Every role'), ROLES.map(([r, name]) => h('option', { value: r }, name))),
            h('label', {}, h('input', { type: 'checkbox', change: (e) => { filter.closed = e.target.checked; people(); } }), ' Closed accounts'));

        const box = h('section', { class: 'people-admin card' },
            h('h3', {}, 'People'),
            h('p', { class: 'people-hint' }, 'Who may use NETTRADES in your organisation, and what for. Nobody can sign up alone: you invite them.'),
            inviteBox, secret, status, invited, search, list, more);

        box.refresh = async () => {
            say('');
            await people();
            await showInvitations();
        };
        return box;
    }

    const api = { ROLES, allowed, message, panel, query };
    root.PeopleAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
