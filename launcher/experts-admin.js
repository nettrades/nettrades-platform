// =============================================================================
// FILE: launcher/experts-admin.js
// PURPOSE:
//   For the administrator of a Coordinator (#238): the subjects that people
//   can ask the organisation's experts about, and who answers for each. The
//   Launcher shows it in Settings when it administers a Coordinator, and the
//   Coordinator's admin console shows the same panel: its image holds a copy
//   of this file, experts-admin.css and dom.js.
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. How long an expert has for a question is one of
//   the settings there.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);

    /** Why it was not done, for a person. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
    }

    /** What a subject needs, in a few words. */
    function summary({ reviewers, waiting }) {
        const who = reviewers === 0 ? 'Nobody answers yet' : `${reviewers} expert${reviewers === 1 ? '' : 's'}`;
        return waiting ? `${who} · ${waiting} waiting for somebody` : who;
    }

    /** How busy an expert is, or why they aren't asked. */
    function busy(r) {
        if (!r.active) return 'This account is closed';
        if (r.away_until) return `Away until ${new Date(r.away_until).toLocaleDateString()}`;
        return `${r.open} of ${r.capacity} at a time${helped(r)}`;
    }

    /** How their answers are rated, when the organisation shows that (reviews.show_ratings). */
    function helped({ ratings, helpful_percent: percent }) {
        if (ratings === undefined) return '';
        return percent === null ? ' · fewer than 5 ratings' : ` · ${percent}% of ${ratings} ratings say it helped`;
    }

    function panel({ call }) {
        const list = h('div', {});
        const status = h('p', { class: 'experts-status', role: 'status' });
        const box = h('section', { class: 'experts-admin card' },
            h('h3', {}, 'Experts'),
            h('p', { class: 'experts-hint' }, 'People can have an answer of the AI checked by a colleague, or ask one instead. Make a subject for what they ask about, and choose who answers.'),
            list, status);
        let open = null; // the ID of the subject whose experts are shown

        const say = (text, bad = false) => {
            status.className = `experts-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };

        /** Does something, then shows the list as it is now. */
        async function change(method, path, body, done) {
            const r = await call(method, path, body);
            if (r.ok) await box.refresh();
            say(r.ok ? done : `Not done: ${failure(r)}`, !r.ok);
            return r.ok;
        }

        /** The fields for a subject's name and text. */
        function form(field, send, cancel) {
            const name = h('input', { type: 'text', maxlength: 100, required: true, value: field.name, placeholder: 'For example: Contracts', 'aria-label': 'Name of the subject' });
            const about = h('input', { type: 'text', maxlength: 500, value: field.about, placeholder: 'What belongs to it (optional)', 'aria-label': 'What belongs to it' });
            return h('form', { class: 'experts-form', submit: (e) => { e.preventDefault(); send({ name: name.value, about: about.value }); } },
                name, about, h('button', { type: 'submit', class: 'btn btn-primary' }, cancel ? 'Save' : 'Add subject'), cancel && button('Cancel', cancel));
        }

        /** Finds a person while their name is typed. */
        function finder(field, there) {
            const found = h('ul', { class: 'experts-found' });
            let latest = 0;
            const look = async () => {
                const mine = ++latest;
                const r = await call('GET', `/identity/people?limit=8&q=${encodeURIComponent(input.value.trim())}`);
                if (mine !== latest) return; // something else was typed meanwhile
                if (!r.ok) return say(`Not found: ${failure(r)}`, true);
                const people = r.data.people.filter((p) => !there.has(p.principal_id));
                found.replaceChildren(...(people.length ? people.map((p) => h('li', {},
                    button(p.email && p.email !== p.name ? `${p.name} (${p.email})` : p.name,
                        () => change('PUT', `/review-fields/${field.field_id}/reviewers/${p.principal_id}`, undefined, `${p.name} answers for ${field.name} now.`))))
                    : [h('li', {}, 'Nobody found. A person must have signed in once.')]));
            };
            const input = h('input', { type: 'search', placeholder: 'Add an expert: name or e-mail address', 'aria-label': `Add an expert for ${field.name}`, input: look, focus: look });
            return h('div', {}, input, found);
        }

        async function experts(field) {
            const r = await call('GET', `/review-fields/${field.field_id}/reviewers`);
            if (!r.ok) return h('p', { class: 'failed' }, failure(r));
            const people = r.data.reviewers;
            return h('div', { class: 'experts-people' },
                h('ul', {}, people.map((p) => h('li', {},
                    h('span', {}, h('strong', {}, p.name), h('small', {}, busy(p))),
                    button('Remove', () => change('DELETE', `/review-fields/${field.field_id}/reviewers/${p.principal_id}`, undefined, `${p.name} no longer answers for ${field.name}.`))))),
                finder(field, new Set(people.map((p) => p.principal_id))));
        }

        async function row(field) {
            const { field_id: id, name } = field;
            const el = h('li', {});
            const show = async () => el.replaceChildren(
                h('div', { class: 'experts-field' },
                    h('span', {}, h('strong', {}, name), h('small', {}, [field.about, summary(field)].filter(Boolean).join(' · '))),
                    h('span', { class: 'experts-buttons' },
                        button(open === id ? 'Close' : 'Experts', () => { open = open === id ? null : id; return box.refresh(); }),
                        button('Change', () => el.replaceChildren(form(field, (body) => change('PUT', `/review-fields/${id}`, body, 'Saved.'), show))),
                        button('Remove', () => {
                            say('');
                            status.append(h('strong', {}, `No more questions about ${name}?`), ' Open ones are still answered. ',
                                button('Go back', () => say('')), ' ',
                                button('Remove it', () => change('DELETE', `/review-fields/${id}`, undefined, `${name} is removed.`), 'danger'));
                        }))),
                open === id && await experts(field) || '');
            await show();
            return el;
        }

        box.refresh = async () => {
            const r = await call('GET', '/review-fields/overview');
            say('');
            if (!r.ok) return list.replaceChildren(h('p', { class: 'failed' }, failure(r)), button('Try again', box.refresh));
            const rows = await Promise.all(r.data.fields.map(row));
            return list.replaceChildren(h('ul', { class: 'experts-fields' }, rows),
                form({ name: '', about: '' }, (body) => change('POST', '/review-fields', body, `${body.name.trim()} is added. Now choose who answers for it.`)));
        };
        return box;
    }

    const api = { busy, panel, summary };
    root.ExpertsAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
