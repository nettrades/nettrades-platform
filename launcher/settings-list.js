// =============================================================================
// FILE: launcher/settings-list.js
// PURPOSE:
//   The settings of the Coordinator (#277, src/core/settings.py): what each
//   one does, its value, its limits and its default. The Launcher shows it in
//   Settings when it administers a Coordinator, and the Coordinator's admin
//   console shows the same panel: its image holds a copy of this file,
//   settings-list.css and dom.js.
//
//   The Coordinator says which settings there are, so a new one appears here
//   by itself. It also checks a value once more, and its answer is shown.
//
//   Keeping records for a shorter time deletes the older ones, and nothing
//   brings them back. So the panel says so and asks first.
//
//   The panel asks the Coordinator through call(method, path, body), which
//   the page provides: a promise of { ok, status, data }, with an error for a
//   person when the Coordinator didn't answer.
//
//   Loaded as a plain script after dom.js (SettingsList); the tests load the
//   functions without a page through module.exports.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    /** The settings under their headings, in the Coordinator's order: [[heading, settings], ...]. */
    function groups(settings) {
        const found = new Map();
        for (const s of settings) found.set(s.group, [...(found.get(s.group) || []), s]);
        return [...found];
    }

    /** What was typed: { value } or { error }. */
    function read(text, setting) {
        const value = /^\d{1,9}$/.test(text.trim()) ? Number(text) : NaN;
        if (value >= setting.minimum && value <= setting.maximum) return { value };
        return { error: `Enter a whole number from ${setting.minimum} to ${setting.maximum}.` };
    }

    const isYesNo = (setting) => setting.type === 'yes_no';
    const named = (setting, value) => (isYesNo(setting) ? ['No', 'Yes'][value] : value);

    /** True when the change deletes records that are kept now. */
    const deletes = (setting, value) => setting.key.startsWith('retention.') && value < setting.value;

    /** Who changed it last, or that nobody has. */
    function origin(setting) {
        if (!setting.changed_at) return 'This is the default.';
        const who = setting.changed_by_name || 'an administrator';
        return `Changed by ${who}, ${new Date(setting.changed_at).toLocaleDateString()}. The default is ${named(setting, setting.default)}.`;
    }

    function panel({ call }) {
        const box = h('section', { class: 'settings-list card' });
        let rows = [];

        const failure = (r) => {
            const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
            return r.status === 404 && r.data && r.data.detail === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
        };

        function row(setting) {
            const id = `setting-${setting.key}`;
            const input = isYesNo(setting)
                ? h('select', { id, 'aria-describedby': `${id}-about` }, [0, 1].map((v) => h('option', { value: v, selected: v === setting.value }, named(setting, v))))
                : h('input', { type: 'number', id, value: setting.value, min: setting.minimum, max: setting.maximum, step: 1, 'aria-describedby': `${id}-about` });
            const save = h('button', { type: 'button', class: 'btn btn-secondary', disabled: true }, 'Save');
            const reset = h('button', { type: 'button', class: 'btn btn-secondary', disabled: setting.value === setting.default }, 'Default');
            const status = h('p', { class: 'settings-list-status', role: 'status' });
            const say = (text, bad = false) => {
                status.className = `settings-list-status${bad ? ' failed' : ''}`;
                status.replaceChildren(text);
            };

            async function send(value) {
                for (const el of [input, save, reset]) el.disabled = true;
                const r = await call('PUT', `/settings/${setting.key}`, { value });
                if (!r.ok) {
                    for (const el of [input, save, reset]) el.disabled = false;
                    return say(`Not saved: ${failure(r)}`, true);
                }
                show(r.data.settings);
                return rows.find((x) => x.key === setting.key).say('Saved.');
            }

            /** Saves; first asks when older records would be deleted. */
            function ask(value, sent = value) {
                if (!deletes(setting, value)) return send(sent);
                const no = h('button', { type: 'button', class: 'btn btn-secondary', click: () => { say(''); input.focus(); } }, 'Go back');
                say('');
                status.append(h('strong', {}, `Records older than ${value} ${setting.unit} are then deleted, within a day.`),
                    " They can't be brought back.",
                    h('span', { class: 'settings-list-answers' }, no,
                        h('button', { type: 'button', class: 'btn btn-danger', click: () => send(sent) }, 'Save and delete them')));
                return no.focus();
            }

            input.addEventListener('input', () => {
                const { value, error } = read(input.value, setting);
                save.disabled = Boolean(error) || value === setting.value;
                say(error || '', Boolean(error));
            });
            input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !save.disabled) save.click(); });
            save.addEventListener('click', () => ask(read(input.value, setting).value));
            reset.addEventListener('click', () => ask(setting.default, null));

            const el = h('li', {},
                h('div', { class: 'settings-list-about', id: `${id}-about` },
                    h('label', { for: id }, setting.about),
                    h('small', {}, [origin(setting), setting.hint].filter(Boolean).join(' '))),
                h('div', { class: 'settings-list-value' }, input, h('span', {}, setting.unit), save, reset),
                status);
            return { key: setting.key, el, say };
        }

        function show(settings) {
            rows = settings.map(row);
            const element = new Map(rows.map((r) => [r.key, r.el]));
            box.replaceChildren(...groups(settings).flatMap(([heading, inside]) => [
                h('h3', {}, heading), h('ul', {}, inside.map((s) => element.get(s.key)))]));
        }

        box.refresh = async () => {
            const r = await call('GET', '/settings');
            if (r.ok) return show(r.data.settings);
            return box.replaceChildren(h('h3', {}, "The Coordinator's settings"),
                h('p', { class: 'failed' }, failure(r)),
                h('button', { type: 'button', class: 'btn btn-secondary', click: box.refresh }, 'Try again'));
        };
        box.append(h('p', {}, 'Loading…'));
        return box;
    }

    const api = { deletes, groups, origin, panel, read };
    root.SettingsList = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
