// =============================================================================
// FILE: launcher/hours-admin.js
// PURPOSE:
//   When the organisation works (#174, src/core/working_hours.py): the time
//   zone, the hours of each day, public holidays and closures. Big background
//   work waits until these hours are over. In the Launcher's Settings and the
//   Coordinator's admin console; the image of the web pages holds a copy of
//   this file, hours-admin.css and dom.js.
//
//   It is about the organisation and never about a person: who works when is
//   asked nowhere, and the panel says so.
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. The Coordinator checks everything once more, and
//   its answer is shown.
//
//   Loaded as a plain script after dom.js (HoursAdmin); the tests load the
//   functions without a page through module.exports.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const PATH = '/working-hours';
    const DAYS = [['mon', 'Monday'], ['tue', 'Tuesday'], ['wed', 'Wednesday'], ['thu', 'Thursday'], ['fri', 'Friday'], ['sat', 'Saturday'], ['sun', 'Sunday']];
    const MOST_TIMES = 6; // in one day, as in working_hours.py
    const MOST_SHOWN = 5; // of the next holidays, before "and more"

    /** What the form begins with when there are no hours yet: an office. */
    const usual = (zone) => ({
        time_zone: zone, closed: [], holidays: null,
        week: Object.fromEntries(DAYS.slice(0, 5).map(([day]) => [day, [['08:00', '18:00']]])),
    });

    // A field for a time knows no 24:00, the end of a day. There it is 00:00.
    const shownEnd = (time) => (time === '24:00' ? '00:00' : time);
    const sentEnd = (time) => (time === '00:00' ? '24:00' : time);

    /** The saved hours as the form changes them: a copy, with every day in it. */
    function open(hours) {
        const copy = structuredClone(hours);
        for (const [day] of DAYS) copy.week[day] = (copy.week[day] || []).map(([from, to]) => [from, shownEnd(to)]);
        return { ...copy, holidays: copy.holidays || null };
    }

    /** What the Coordinator gets. Throws an Error that says what is missing. */
    function send(draft) {
        const week = {};
        for (const [day, name] of DAYS) {
            const times = draft.week[day] || [];
            if (times.some(([from, to]) => !from || !to)) throw new Error(`${name}: say from when until when.`);
            if (times.length) week[day] = times.map(([from, to]) => [from, sentEnd(to)]);
        }
        const closed = draft.closed.map((c) => {
            if (!c.first) throw new Error('Each closure needs its first day.');
            return { first: c.first, last: c.last || c.first, name: c.name.trim() };
        });
        return { time_zone: draft.time_zone.trim(), week, closed, ...(draft.holidays ? { holidays: draft.holidays } : {}) };
    }

    /** What is now, in a sentence. */
    function now(said) {
        if (!said.hours) return 'No working hours are set, so big background work starts at any time.';
        const until = said.until ? new Date(said.until).toLocaleString([], { weekday: 'long', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit', timeZone: said.hours.time_zone }) : null;
        const what = said.working_now ? 'It is working time now' : 'It is not working time now, so big background work may start';
        return `${what}${until ? `. That changes on ${until} (${said.hours.time_zone})` : ''}.`;
    }

    const day = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString([], { day: 'numeric', month: 'long', year: 'numeric' });
    /** The names of countries come from the browser, in the person's language. */
    function countryName(code) {
        try { return new Intl.DisplayNames(undefined, { type: 'region' }).of(code) || code; } catch { return code; }
    }

    function failure(r) {
        const why = (r.data && r.data.detail) || r.error;
        if (r.status === 404) return 'This Coordinator is too old for this. Update it first.';
        return typeof why === 'string' ? why : 'the Coordinator gave no answer';
    }

    const button = (text, click, look = 'secondary', label = null) => h('button', { type: 'button', class: `btn btn-${look}`, click, 'aria-label': label }, text);

    function panel({ call }) {
        const status = h('p', { class: 'hours-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `hours-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const about = h('p', {});
        const content = h('div', {});
        let countries = null;

        // ─── The days of the week ───
        function dayRow(draft, key, name) {
            const times = h('div', { class: 'hours-times' });
            const draw = () => {
                const list = draft.week[key];
                times.replaceChildren(...(list.length ? list.map((time, i) => {
                    const field = (at, what) => h('input', { type: 'time', required: true, value: time[at], 'aria-label': `${name}, ${what}`, input: (e) => { time[at] = e.target.value; next(); } });
                    // A night shift, in words, so that nobody takes it for a mistake.
                    const night = h('small', {});
                    const next = () => { night.textContent = time[0] && time[1] && time[1] !== '00:00' && time[1] < time[0] ? 'until the next day' : ''; };
                    next();
                    return h('span', { class: 'hours-time' }, field(0, 'from'), '–', field(1, 'until'), night,
                        button('✕', () => { list.splice(i, 1); draw(); }, 'secondary', `${name}: take ${time[0]} away`));
                }) : [h('span', { class: 'hours-free' }, 'Free')]),
                ...(list.length < MOST_TIMES ? [button(list.length ? '+' : 'Add hours', () => { list.push(list.length ? ['', ''] : ['08:00', '18:00']); draw(); }, 'secondary', `${name}: add hours`)] : []));
            };
            draw();
            return h('div', { class: 'hours-day', role: 'group', 'aria-label': name }, h('span', {}, name), times);
        }

        // ─── Public holidays ───
        function holidayPart(draft) {
            const next = h('p', { class: 'hours-hint' });
            const country = h('select', { 'aria-label': 'Country of the public holidays' });
            const part = h('select', { 'aria-label': 'Part of the country' });
            let asked = 0;
            async function show() {
                const mine = ++asked;
                next.textContent = '';
                if (!draft.holidays) return;
                const { country: code, part: of } = draft.holidays;
                const r = await call('GET', `${PATH}/holidays/${code}${of ? `?part=${encodeURIComponent(of)}` : ''}`);
                if (mine !== asked) return; // something else was chosen meanwhile
                const days = r.ok ? r.data.days : [];
                const more = days.length - MOST_SHOWN;
                next.textContent = r.ok
                    ? days.length ? `Next: ${days.slice(0, MOST_SHOWN).map((d) => `${d.name} (${day(d.day)})`).join(', ')}${more > 0 ? `, and ${more} more in the next twelve months` : ''}.` : 'None is known there for the next twelve months.'
                    : `They can't be shown: ${failure(r)}`;
            }
            const option = (value, text, chosen) => h('option', { value, selected: chosen }, text);
            function parts() {
                const of = draft.holidays ? countries[draft.holidays.country] || [] : [];
                part.hidden = !of.length;
                part.replaceChildren(option('', 'Only those of the whole country', !(draft.holidays || {}).part), ...of.map((p) => option(p.code, p.name, draft.holidays.part === p.code)));
            }
            country.addEventListener('change', () => { draft.holidays = country.value ? { country: country.value, part: null } : null; parts(); show(); });
            part.addEventListener('change', () => { draft.holidays.part = part.value || null; show(); });
            const names = Object.keys(countries).map((code) => [code, countryName(code)]).sort((a, b) => a[1].localeCompare(b[1]));
            country.replaceChildren(option('', 'No public holidays', !draft.holidays), ...names.map(([code, name]) => option(code, name, (draft.holidays || {}).country === code)));
            parts();
            show();
            return [h('div', { class: 'hours-row' }, country, part), next];
        }

        // ─── Closures ───
        function closures(draft) {
            const list = h('div', {});
            const draw = () => list.replaceChildren(...draft.closed.map((c, i) => {
                const field = (key, type, label, more = {}) => h('input', { type, value: c[key], 'aria-label': label, input: (e) => { c[key] = e.target.value; }, ...more });
                return h('div', { class: 'hours-row' }, field('name', 'text', 'What it is', { maxlength: 100, placeholder: 'For example: Winter break' }),
                    h('span', { class: 'hours-time' }, field('first', 'date', 'First day', { required: true }), '–', field('last', 'date', 'Last day')),
                    button('✕', () => { draft.closed.splice(i, 1); draw(); }, 'secondary', `Take the closure ${c.name || i + 1} away`));
            }), button('Add a closure', () => { draft.closed.push({ first: '', last: '', name: '' }); draw(); }));
            draw();
            return list;
        }

        async function save(hours, done) {
            say('Saving…');
            const r = await call('PUT', PATH, { hours });
            if (!r.ok) return say(`Not saved: ${failure(r)}`, true);
            show(r.data);
            return say(done);
        }

        function form(hours, had) {
            const draft = open(hours);
            const zones = h('datalist', { id: 'hours-zones' }, Intl.supportedValuesOf('timeZone').map((z) => h('option', { value: z })));
            const submit = (e) => {
                e.preventDefault();
                let body;
                try { body = send(draft); } catch (wrong) { return say(wrong.message, true); }
                return save(body, 'Saved. Big background work follows it within a minute.');
            };
            return h('form', { class: 'hours-form', submit },
                h('label', {}, 'Time zone', h('input', { type: 'text', list: 'hours-zones', required: true, value: draft.time_zone, autocomplete: 'off', spellcheck: 'false', input: (e) => { draft.time_zone = e.target.value; } })), zones,
                h('h4', {}, 'Hours'), DAYS.map(([key, name]) => dayRow(draft, key, name)),
                h('h4', {}, 'Public holidays'), h('p', { class: 'hours-hint' }, 'They count as free days, every year. You don\'t have to add them again.'),
                countries ? holidayPart(draft) : h('p', { class: 'failed' }, 'The countries can\'t be shown at the moment.'),
                h('h4', {}, 'Closures'), h('p', { class: 'hours-hint' }, 'Other whole days on which nobody works.'), closures(draft),
                h('div', { class: 'hours-row' }, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Save'),
                    had && button('Take the working hours away', () => save(null, 'The working hours are gone. Nothing waits for them any more.')),
                    !had && button('Cancel', () => refresh())));
        }

        /** For somebody who may only read: the same in words. */
        function words({ week, closed, holidays, time_zone: zone }) {
            const place = holidays && [countryName(holidays.country), ((countries || {})[holidays.country] || []).filter((p) => p.code === holidays.part).map((p) => p.name)].flat().join(', ');
            return h('ul', { class: 'hours-list' }, h('li', {}, `Time zone: ${zone}`),
                DAYS.map(([key, name]) => h('li', {}, `${name}: ${(week[key] || []).map(([a, b]) => `${a}–${b}`).join(', ') || 'free'}`)),
                h('li', {}, `Public holidays: ${place || 'none'}`),
                closed.map((c) => h('li', {}, `Closed: ${c.name ? `${c.name}, ` : ''}${day(c.first)}${c.last === c.first ? '' : ` – ${day(c.last)}`}`)));
        }

        function show(said) {
            about.textContent = now(said);
            const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
            if (said.hours) content.replaceChildren(said.may_change ? form(said.hours, true) : words(said.hours));
            else content.replaceChildren(...(said.may_change ? [button('Set working hours', () => { say(''); content.replaceChildren(form(usual(zone), false)); }, 'primary')] : []));
        }

        async function refresh() {
            say('');
            const [r, places] = await Promise.all([call('GET', PATH), countries ? null : call('GET', `${PATH}/holidays`)]);
            if (places && places.ok) countries = places.data.countries;
            if (r.ok) return show(r.data);
            about.textContent = '';
            return content.replaceChildren(h('p', { class: 'failed' }, failure(r)), button('Try again', refresh));
        }

        const box = h('section', { class: 'hours-admin card' },
            h('h3', {}, 'Working hours'),
            h('p', { class: 'hours-hint' }, 'Work that keeps the computers busy, such as checking the whole record of changes, waits until your organisation doesn\'t work, a day at most. This is about the organisation: when a person works is asked and kept nowhere.'),
            about, content, status);
        box.refresh = refresh;
        return box;
    }

    const api = { now, open, panel, send, usual };
    root.HoursAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
