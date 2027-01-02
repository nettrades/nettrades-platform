// =============================================================================
// FILE: launcher/diagnosis-admin.js
// PURPOSE:
//   What works, what doesn't, why, and what to do about it (#891,
//   src/core/diagnosis.py). For the Launcher's Organisation and the
//   Coordinator's admin console:
//     DiagnosisAdmin.panel({ call })
//   What needs somebody stands first. What can't be looked at because of
//   something else is named there, and not as a fault of its own. What works
//   and what isn't used here are folded away.
//
//   The Coordinator decides what is a fault and writes the sentences. This page
//   only puts them in order, so a new check needs no change here.
//
//   Beside something that an administrator can repair from here is a button
//   (#892). It asks for the same operation as the page Services, Connections or
//   Background jobs does, never for anything of its own. Before people notice
//   anything it asks. It says "works" only when that operation said so.
//
//   Below the results an administrator can have the support file made (#893,
//   support-file-admin.js).
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does, and looks as the connections do
//   (connections-admin.css). The image of the web pages holds a copy of this
//   file and dom.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const LOOK_AGAIN = 3000; // ms, while something is waited for
    // A page that nobody uses stops asking, so the person is signed out in time.
    const LOOK_FOR = 15 * 60 * 1000;
    const DOCTOR = './scripts/nettrades doctor';

    // Every outcome: [sign, words]. The order is that of the page.
    const OUTCOMES = {
        fails: ['🔴', 'Doesn\'t work'],
        limited: ['🟡', 'Works, with a limit'],
        not_known: ['⚪', 'Not known'],
        works: ['🟢', 'Works'],
        not_used: ['➖', 'Not used here'],
    };
    const signOf = (outcome) => (Object.hasOwn(OUTCOMES, outcome) ? OUTCOMES[outcome] : OUTCOMES.not_known);

    /**
     * The checks in the order of the page: { needs, works, unused }. One that
     * can't be looked at because of another is in that one's behind.
     */
    function inOrder(checks) {
        const order = Object.keys(OUTCOMES);
        const named = new Set(checks.map((c) => c.id));
        const has = (c) => !!c.because && named.has(c.because);
        const rows = checks.filter((c) => !has(c)).map((c) => ({ ...c, behind: checks.filter((o) => o.because === c.id) }));
        const quiet = (c) => c.behind.length === 0 && (c.outcome === 'works' || c.outcome === 'not_used');
        return {
            needs: rows.filter((c) => !quiet(c)).sort((a, b) => order.indexOf(a.outcome) - order.indexOf(b.outcome)),
            works: rows.filter((c) => quiet(c) && c.outcome === 'works'),
            unused: rows.filter((c) => quiet(c) && c.outcome === 'not_used'),
        };
    }

    /** One sentence for the whole page. */
    function summary({ needs }) {
        const bad = needs.filter((c) => c.outcome === 'fails').length;
        const limited = needs.filter((c) => c.outcome === 'limited').length;
        const said = [bad && `${bad} ${bad === 1 ? 'doesn\'t' : 'don\'t'} work`, limited && `${limited} ${limited === 1 ? 'works' : 'work'} with a limit`].filter(Boolean);
        if (said.length) return `${said.join(', and ')}.`;
        return needs.length ? 'Nothing that could be looked at has a fault.' : 'Everything works.';
    }

    /** When something was looked at, for a person. */
    function ago(at, now = Date.now()) {
        const minutes = Math.floor((now - Date.parse(at)) / 60000);
        if (!(minutes >= 1)) return 'just now';
        const [n, unit] = minutes < 60 ? [minutes, 'minute'] : minutes < 48 * 60 ? [Math.floor(minutes / 60), 'hour'] : [Math.floor(minutes / 1440), 'day'];
        return `${n} ${unit}${n === 1 ? '' : 's'} ago`;
    }

    /** Why the page can't be shown. Without the Coordinator nobody can look from here. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        if (r.status === 404 && said === 'Not Found') return 'This Coordinator is too old for this. Update it first.';
        if (r.status >= 400 && r.status < 500) return said;
        return `The Coordinator doesn't answer, so this page can't say why. Is it just starting? Otherwise run this on its server: ${DOCTOR}`;
    }

    // The buttons beside a result: what stands on them.
    const DO = { start: 'Start', restart: 'Restart', test: 'Test again', run: 'Run now' };
    /** Whether the Coordinator refused, so that surely nothing happened. */
    const refused = (r) => r.status >= 400 && r.status < 500;
    const UNSURE = 'The Coordinator didn\'t answer, so nobody knows whether this was asked for. Look at the results again before you press it once more.';

    /**
     * How the last run of a job ended: [text, whether it failed], or null while
     * it waits or goes on. before: when the run before it was started.
     */
    function ranAs(job, before) {
        if (!job || ['queued', 'running'].includes(job.last_state) || job.last_started_at === before) return null;
        return job.last_state === 'done' ? [`“${job.about}” ran without an error.`, false] : [`“${job.about}” failed again. More is under Background jobs.`, true];
    }

    const button = (text, click, look = 'secondary', more = {}) => h('button', { type: 'button', class: `btn btn-${look}`, click, ...more }, text);

    function panel({ call }) {
        let has = null;
        let waiting = null; // the timer, while connected systems are tested
        let until = 0; // when the waiting ends
        let asking = null; // the item that somebody is asked about
        let doing = null; // what is done at the moment, as a sentence
        const support = root.SupportFile ? root.SupportFile.part({ call, failure }) : null;
        const buttons = h('div', { class: 'connections-buttons' });
        const inside = h('div', {});
        const status = h('p', { class: 'connections-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };

        // The server names its services as Docker does.
        const titleOf = (check, i) => (check.id === 'server.services' && root.ServicesAdmin ? root.ServicesAdmin.nameOf(i.title) : i.title);
        const keyOf = (i) => (i.button ? `${i.button.do} ${i.button.name}` : '');

        /** One of the things that a check names, such as a connected system. */
        function item(check, i) {
            const title = titleOf(check, i);
            const may = has.may_change && !doing && i.button && Object.hasOwn(DO, i.button.do);
            const asked = may && asking === keyOf(i);
            const press = () => {
                if (i.button.do !== 'restart') return act(check, i, title);
                asking = keyOf(i);
                show();
                return [...inside.querySelectorAll('button')].find((b) => b.textContent === 'Leave it').focus();
            };
            return h('li', {}, title && h('strong', {}, `${title}: `), i.text, i.todo && ` ${i.todo}`, i.at && h('small', {}, `Checked ${ago(i.at)}`),
                may && !asked && h('span', { class: 'connections-buttons' }, button(DO[i.button.do], press, 'secondary', { 'aria-label': `${DO[i.button.do]}: ${title}` })),
                asked && h('span', { class: 'connections-buttons' }, h('span', {}, `Restart ${title}? ${root.ServicesAdmin.notice('restart', i.button.name)}`),
                    button('Leave it', () => { asking = null; show(); }), button('Restart it', () => act(check, i, title), 'primary')));
        }

        const pause = () => new Promise((done) => { setTimeout(done, LOOK_AGAIN); });

        /**
         * Looks until found(data) says how something went. null: nobody knows,
         * because the time is over or the page was left.
         */
        async function wait(path, found) {
            const end = Date.now() + LOOK_FOR;
            while (Date.now() < end && box.isConnected) {
                await pause();
                // An answer that doesn't come is no result: it may be the
                // Coordinator itself that starts again.
                const r = await call('GET', path);
                if (refused(r)) return null;
                const went = r.ok ? found(r.data) : null;
                if (went) return went;
            }
            return null;
        }

        // Each asks once, never again by itself. Then [text, whether it failed],
        // null when nobody knows how it went, or the answer that refused it.
        const ACTS = {
            async test({ name }, title) {
                const r = await call('POST', `/connections/${name}/test`);
                if (!r.ok) return r;
                const { problem, status: how } = r.data;
                if (how === 'ok') return [`${title} answers.`, false];
                return [`${title}: ${problem ? `${problem.wrong} ${problem.todo}` : 'It still doesn\'t answer.'}`, true];
            },
            async run({ name }) {
                const jobOf = (jobs) => jobs.find((j) => j.name === name);
                const then = await call('GET', '/jobs');
                if (!then.ok) return then;
                const before = (jobOf(then.data) || {}).last_started_at;
                const r = await call('POST', `/jobs/${name}/run`);
                return r.ok ? wait('/jobs', (jobs) => ranAs(jobOf(jobs), before)) : r;
            },
            async service({ do: what, name }, title, check) {
                const r = await call('POST', '/service-desk/orders', { what, service: name, check });
                if (!r.ok) return r;
                // The result of an earlier order isn't the one of this.
                const old = r.data.result ? r.data.result.id : null;
                return wait('/service-desk', (d) => {
                    if (d.result && d.result.id !== old && d.result.service === name) return root.ServicesAdmin.said(d.result);
                    return d.asked ? null : [`${title}: this was taken back, or the server didn't come for it.`, true];
                });
            },
        };

        /** What a button does. Only one at a time. */
        async function act(check, i, title) {
            if (doing) return;
            asking = null;
            const b = i.button;
            const service = b.do === 'start' || b.do === 'restart';
            doing = service ? `${DO[b.do]}: ${title}. The server comes for it within a minute.` : `${DO[b.do]}: ${title}.`;
            say(`⏳ ${doing}`);
            show();
            const went = await (service ? ACTS.service : ACTS[b.do])(b, title, check.id);
            doing = null;
            await load();
            if (Array.isArray(went)) say(...went);
            else if (!went) say(`${title}: nobody knows yet how it went. Look at the results again in a minute.`, true);
            else say(refused(went) ? `Not done: ${failure(went)}` : UNSURE, true);
        }

        function row(c) {
            const [sign, words] = signOf(c.outcome);
            const quiet = c.outcome === 'works' || c.outcome === 'not_used';
            return h('li', { 'data-check': c.id, 'data-outcome': c.outcome },
                h('p', {}, h('span', { 'aria-hidden': 'true' }, `${sign} `), h('strong', {}, c.title), h('span', { class: quiet ? 'connections-says' : '' }, ` · ${words}`), ` · ${c.text}`),
                !quiet && c.outcome !== 'not_known' && h('p', {}, `What it means: ${c.means}`),
                c.todo && h('p', { class: 'connections-look' }, `What to do: ${c.todo}`),
                c.items.length > 0 && h('ul', { class: 'diagnosis-items' }, c.items.map((i) => item(c, i)), c.more > 0 && h('li', {}, `and ${c.more.toLocaleString()} more`)),
                c.behind.length > 0 && h('p', {}, `Because of this, nobody can say how these are: ${c.behind.map((b) => b.title).join(', ')}.`),
                h('small', {}, `Checked ${ago(c.at)}`, has.details && ` · ${c.id} · ${c.took_ms} ms`),
                has.details && Object.keys(c.technical || {}).length > 0 && h('details', {}, h('summary', {}, 'Technical answer'), h('code', {}, JSON.stringify(c.technical, null, 1))));
        }

        const folded = (title, rows) => rows.length > 0 && h('details', {}, h('summary', {}, `${title} (${rows.length})`), h('ul', { class: 'connections-list' }, rows.map(row)));

        function show() {
            const sorted = inOrder(has.checks);
            const open = [...inside.children].filter((d) => d.open).map((d) => d.dataset.part);
            const parts = [
                h('p', { class: 'diagnosis-summary' }, h('strong', {}, summary(sorted))),
                has.details && h('p', { class: 'connections-hint' }, `More detail until ${new Date(has.details.until).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}, switched on by ${has.details.by}.`,
                    has.versions && ` Versions: ${Object.entries(has.versions).map(([k, v]) => `${k} ${v}`).join(', ')}.`),
                sorted.needs.length > 0 && h('ul', { class: 'connections-list' }, sorted.needs.map(row)),
                folded('What works', sorted.works), folded('What isn\'t used here', sorted.unused),
            ].filter(Boolean);
            // What somebody has opened stays open when the page looks again.
            for (const d of parts) {
                if (d.tagName !== 'DETAILS') continue;
                d.dataset.part = d.querySelector('summary').textContent.replace(/ \(\d+\)$/, '');
                d.open = open.includes(d.dataset.part);
            }
            inside.replaceChildren(...parts);
            buttons.replaceChildren(...(has.may_change ? [
                has.checking ? h('span', {}, '⏳ The connected systems and the server are checked. That can take some minutes.') : button('Check now', check, 'primary'),
                button(has.details ? 'Less detail' : 'More detail for an hour', () => details(!has.details)),
            ] : []));
        }

        function take(data) {
            has = data;
            show();
            clearTimeout(waiting);
            if (data.checking && Date.now() < until) waiting = setTimeout(() => { if (box.offsetParent) load(); }, LOOK_AGAIN);
        }

        async function load() {
            const r = await call('GET', '/diagnosis');
            if (r.ok) return take(r.data);
            buttons.replaceChildren(button('Look again', refresh));
            return inside.replaceChildren(h('p', { class: 'failed' }, failure(r)));
        }

        async function change(method, path, body) {
            const r = await call(method, path, body);
            say(r.ok ? '' : `Not done: ${failure(r)}`, !r.ok);
            if (r.ok) take(r.data);
        }
        function check() {
            until = Date.now() + LOOK_FOR;
            return change('POST', '/diagnosis/checks');
        }
        const details = (on) => change('PUT', '/diagnosis/details', { on });

        async function refresh() {
            until = Date.now() + LOOK_FOR;
            asking = null;
            if (!doing) say('');
            await load();
            if (support) await support.refresh(!!has && has.may_change);
        }

        const box = h('section', { class: 'connections-admin diagnosis-admin card' },
            h('h3', {}, 'Diagnosis'),
            h('p', { class: 'connections-hint' }, 'What works, what doesn\'t, and what to do about it. Opening this page changes nothing and asks no other system. “Check now” tests the connected systems and the installation on the server.'),
            buttons, inside, status, support);
        box.refresh = refresh;
        return box;
    }

    const api = { DO, OUTCOMES, ago, failure, inOrder, panel, ranAs, summary };
    root.DiagnosisAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
