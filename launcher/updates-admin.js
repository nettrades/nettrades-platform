// =============================================================================
// FILE: launcher/updates-admin.js
// PURPOSE:
//   The updates of the Coordinator (#602, src/core/routes/updates.py): the
//   installed version, a new major version and the administrator's word about
//   it, when updates are installed, and what the updater did. In the Launcher
//   under Organisation and in the Coordinator's admin console; the image of the
//   web pages holds a copy of this file, updates-admin.css and dom.js.
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. The Coordinator decides what is allowed. The updater
//   on the server comes for a choice every few minutes.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const LOOK_AGAIN = 15000; // ms, while the updater is waited for
    const SOON = 'The updater comes for it within a few minutes.';

    /** Why it was not done, for a person. */
    function failure(r) {
        const why = (r.data && r.data.detail) || r.error;
        if (typeof why === 'string') return why;
        return Array.isArray(why) && why[0] ? why[0].msg : 'the Coordinator gave no answer';
    }

    const major = (version) => parseInt(version, 10) || 0;
    const time = (at) => new Date(at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });

    /** The new major version, if there is one: { version, major, changes, approved, by, where }. */
    function waiting(data) {
        const next = data.report && data.report.next;
        if (!next) return null;
        const said = data.decision;
        const approved = Boolean(said) && said.major === major(next.version);
        return { version: next.version, major: major(next.version), changes: next.changes || [], approved, by: approved ? said.by : '', where: approved ? said.where : '' };
    }

    /** What counts from the updater's next visit on: the server's file, the administrator's choices, the rest. */
    function settings(data) {
        const own = Object.entries(data.settings).filter(([name]) => !data.report.fixed.includes(name));
        return { ...data.report.policy, ...Object.fromEntries(own) };
    }

    /** Is there something that “Update now” would install? */
    function newer(data) {
        const { report } = data;
        const next = waiting(data);
        if (next && next.approved) return true;
        const known = report.available && report.available !== report.installed && major(report.available) === major(report.installed);
        return Boolean(known) && !/^it is (installed|older)/.test(report.result || '');
    }

    /** How things are, in a sentence or two: { sign, title, text }. */
    function state(data) {
        const { report } = data;
        if (!data.updater) {
            return { sign: '🧰', title: 'This Coordinator has no updater', text: 'It was installed from the source code. Whoever looks after the server brings it up to date with git and the installer. A Coordinator that was installed from a release updates itself.' };
        }
        const last = report.history[0];
        if (last && last.result === 'needs help') return { sign: '🛑', title: 'The Coordinator needs help', text: `The update to version ${last.to} didn't work, and the version before it doesn't pass its checks either. Look at the server: “nettrades doctor”.` };
        if (data.silent) return { sign: '⚠️', title: `Version ${report.installed} is installed`, text: `The updater was last heard of on ${time(data.reported_at)}. Look at the server: “systemctl status nettrades-updater.timer”.` };
        if (report.installing) return { sign: '⏳', title: `Version ${report.installing} is being installed`, text: 'A backup comes first. Then the Coordinator doesn\'t answer for a few minutes. If the new version doesn\'t work, the old one comes back.' };
        const title = `Version ${report.installed} is installed`;
        const now = settings(data);
        const hours = `between ${now.window_start} and ${now.window_end}`;
        const next = waiting(data);
        if (newer(data)) {
            const coming = next && next.approved ? next.version : report.available;
            const comes = now.automatic && /^(it is due|an administrator approved it|it is the version)/.test(next && next.approved ? 'an administrator approved it' : report.result);
            if (comes) return { sign: '⬆️', title, text: `Version ${coming} comes ${hours}, by itself.` };
            const later = now.automatic && /^put off until (\S+)|^it reaches/.exec(report.result);
            if (later) return { sign: '⬆️', title, text: `Version ${coming} is there. It comes by itself, ${later[1] ? `from ${new Date(`${later[1]}T00:00`).toLocaleDateString([], { dateStyle: 'medium' })} on` : 'in the next days'}.` };
            return { sign: '⬆️', title, text: `Version ${coming} is there, but isn't installed by itself: ${now.automatic ? report.result : 'automatic updates are off'}.` };
        }
        if (report.pin) return { sign: '📌', title, text: `It is kept at version ${report.pin}, as the server's updater.json says.` };
        if (/^(it is|automatic updates|an administrator)/.test(report.result || '') || next) {
            return { sign: '✅', title, text: `It is the newest of version ${major(report.installed)}. ${now.automatic ? `Patches come by themselves, ${hours}.` : 'Automatic updates are off.'}` };
        }
        return { sign: 'ℹ️', title, text: report.result ? `The last look: ${report.result}.` : 'The updater hasn\'t looked for a new version yet.' };
    }

    /** One line of the history. */
    function told(a) {
        const text = {
            installed: `Version ${a.to} was installed`,
            'went back': a.by_hand ? `Somebody went back to version ${a.to}` : `Version ${a.to} didn't work here, so version ${a.from} came back`,
            'not started': `The update to version ${a.to} wasn't started. Nothing was changed`,
            'needs help': `The update to version ${a.to} didn't work, and version ${a.from} didn't start either`,
        }[a.result] || `${a.from} to ${a.to}: ${a.result}`;
        return { sign: a.result === 'installed' ? '✅' : a.by_hand ? '↩️' : '⚠️', text };
    }

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);

    function panel({ call }) {
        const status = h('p', { class: 'updates-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `updates-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const inside = h('div', { class: 'updates-inside' });
        let timer = null;

        /** Sends a choice, shows how it is now, and says what comes next. */
        async function choose(method, path, body, done) {
            const r = await call(method, `/updates${path}`, body);
            if (r.ok) draw(r.data); else await refresh();
            say(r.ok ? done : `Not done: ${failure(r)}`, !r.ok);
        }

        function majorPart(data) {
            const next = waiting(data);
            if (!next) return null;
            const now = settings(data);
            const approve = () => choose('PUT', '/approval', { major: next.major }, `Version ${next.major} is approved. ${now.automatic ? `It is installed between ${now.window_start} and ${now.window_end}.` : 'Automatic updates are off, so press “Update now” when you want it.'}`);
            return h('section', { class: 'updates-major' },
                h('h4', {}, next.approved ? `☑️ Version ${next.version} is approved` : `🆕 Version ${next.version} waits for you`),
                h('p', {}, next.approved
                    ? `Approved by ${next.by}${next.where === 'server' ? ', on the server' : ''}.`
                    : `This is a new major version, so something can work differently. It is installed only when you approve it. Until then version ${major(data.report.installed)} keeps getting its patches.`),
                next.changes.length > 0 && h('p', {}, h('strong', {}, 'What changes')),
                next.changes.length > 0 && h('ul', { class: 'updates-changes' }, next.changes.map((text) => h('li', {}, text))),
                h('p', { class: 'updates-hint' }, 'A backup is made first. If the new version doesn\'t pass its checks, the installed one comes back.'),
                data.may_change && h('div', { class: 'updates-buttons' }, next.approved
                    ? button('Take the approval back', () => choose('DELETE', '/approval', undefined, `Version ${next.major} isn't approved any more.`))
                    : button(`Approve version ${next.major}`, approve, 'primary')));
        }

        function settingsPart(data) {
            const now = settings(data);
            const { fixed } = data.report;
            const field = (name, props) => h('input', { name, 'aria-describedby': 'updates-fixed', disabled: !data.may_change || fixed.includes(name), ...props });
            const automatic = field('automatic', { type: 'checkbox', checked: now.automatic });
            const early = field('channel', { type: 'checkbox', checked: now.channel === 'early' });
            const start = field('window_start', { type: 'time', required: true, value: now.window_start });
            const end = field('window_end', { type: 'time', required: true, value: now.window_end });
            const days = field('defer_days', { type: 'number', min: 0, max: 30, required: true, value: now.defer_days });
            const submit = (e) => {
                e.preventDefault();
                const chosen = { automatic: automatic.checked, channel: early.checked ? 'early' : 'stable', window_start: start.value, window_end: end.value, defer_days: Number(days.value) };
                const changed = Object.fromEntries(Object.entries(chosen).filter(([name, value]) => !fixed.includes(name) && value !== now[name]));
                if (!Object.keys(changed).length) return say('Nothing is different.');
                return choose('PUT', '/settings', changed, `Saved. ${SOON}`);
            };
            return h('form', { class: 'updates-form', submit },
                h('h4', {}, 'When updates are installed'),
                h('label', { class: 'updates-tick' }, automatic, h('span', {}, 'Install patches and minor versions by themselves', h('small', {}, 'Switched off, an update comes only when somebody presses “Update now”. Security updates too.'))),
                h('div', { class: 'updates-hours' }, h('label', {}, 'From ', start), h('label', {}, 'to ', end), h('small', {}, `The server's time${data.report.time_zone ? ` (${data.report.time_zone})` : ''}. The Coordinator doesn't answer for a few minutes then.`)),
                h('label', {}, 'Days to wait after a release ', days, h('small', {}, 'Others then have it first. A security update waits a week at most.')),
                h('label', { class: 'updates-tick' }, early, h('span', {}, 'Early versions', h('small', {}, 'New versions before everybody gets them, for a Coordinator that you try things with.'))),
                fixed.length > 0 && h('p', { class: 'updates-hint', id: 'updates-fixed' }, 'What you can\'t change here is set on the server, in /etc/nettrades/updater.json.'),
                data.may_change && h('div', { class: 'updates-buttons' }, h('button', { type: 'submit', class: 'btn btn-secondary' }, 'Save')));
        }

        function draw(data) {
            clearTimeout(timer);
            const { sign, title, text } = state(data);
            const { report } = data;
            const wish = data.asked && { check: 'It will look for updates', install: 'It will update' }[data.asked.what];
            const want = (what, done) => () => choose('POST', '/requests', { what }, done);
            inside.replaceChildren(...[
                h('div', { class: 'updates-now' }, h('span', { class: 'updates-sign', 'aria-hidden': 'true' }, sign), h('div', {}, h('h4', {}, title), h('p', {}, text),
                    report && report.checked_at && h('small', {}, `Last look for updates: ${time(report.checked_at)}`))),
                wish && h('p', { class: 'updates-hint' }, `⏳ Asked for by ${data.asked.by}. ${wish} within a few minutes.`),
                data.updater && data.may_change && !report.installing && h('div', { class: 'updates-buttons' },
                    newer(data) && button('Update now', want('install', `The update begins within a few minutes. ${waiting(data) && waiting(data).approved ? 'It is the new major version. ' : ''}You can close this page.`), 'primary'),
                    button('Look for updates', want('check', SOON))),
                data.updater && majorPart(data),
                data.updater && settingsPart(data),
                data.updater && h('h4', {}, 'What happened'),
                data.updater && (report.history.length ? h('ul', { class: 'updates-history' }, report.history.map((a) => {
                    const line = told(a);
                    return h('li', {}, h('span', {}, `${line.sign} ${line.text}.`), h('small', {}, time(a.at)),
                        a.reason && a.result !== 'installed' && !a.by_hand && h('details', {}, h('summary', {}, 'Why'), h('code', {}, a.reason)));
                })) : h('p', { class: 'updates-hint' }, 'No update has been installed yet.')),
            ].filter(Boolean));
            if (data.asked || (report && report.installing)) watch();
        }

        /** Looks again while the updater is at work; not while somebody writes here. */
        function watch() {
            timer = setTimeout(async () => {
                if (!box.isConnected) return;
                if (document.hidden || !box.offsetParent || inside.contains(document.activeElement)) { watch(); return; }
                const r = await call('GET', '/updates');
                if (r.ok) draw(r.data); else watch(); // it restarts during an update
            }, LOOK_AGAIN);
        }

        async function refresh() {
            const r = await call('GET', '/updates');
            if (r.ok) draw(r.data); else inside.replaceChildren(h('p', { class: 'failed' }, failure(r)), button('Try again', refresh));
        }

        const box = h('section', { class: 'updates-admin card' },
            h('h3', {}, 'Updates of the Coordinator'),
            h('p', { class: 'updates-hint' }, 'Patches and minor versions install by themselves. Your data stays, and so do your settings.'),
            inside, status);
        box.refresh = () => { say(''); return refresh(); };
        return box;
    }

    const api = { newer, panel, settings, state, told, waiting };
    root.UpdatesAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
