// =============================================================================
// FILE: launcher/services-admin.js
// PURPOSE:
//   The services of the Coordinator's server (#778, src/core/service_desk.py):
//   how each one is, and restart, start or stop one. For the Coordinator's
//   admin console:
//     ServicesAdmin.panel({ call })
//   A program on the server does it and comes for an order once a minute, so
//   the page says what waits and looks again until it is done. It keeps looking
//   while the Coordinator is away, because that may be the service that starts
//   again. It looks as the connections do (connections-admin.css).
//
//   The Launcher takes the names and the states from here for the Coordinator
//   on its own computer (page/services.js), which it reaches without waiting.
//   The image of the web pages holds a copy of this file and dom.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const LOOK_AGAIN = 5000; // ms, while the server is waited for
    // A page that nobody uses stops asking, so the person is signed out in time.
    const LOOK_FOR = 15 * 60 * 1000;

    // What each service (deploy/docker/docker-compose.yaml) is for. One that
    // isn't here is shown with its own name.
    const SERVICES = {
        traefik: ['Entrance', 'takes every request from the network, encrypted'], 'nettrades-ui': ['Web interface', 'the pages that people see'],
        'langgraph-server': ['AI Router', 'answers questions and runs the agents'], keycloak: ['Sign-in', 'accounts and passwords'], postgres: ['Database', 'everything that is kept'],
        valkey: ['Short-term memory', 'what is needed for a moment'], openbao: ['Safe', 'passwords and keys'], 'openbao-unseal': ['Safe, opening', 'opens it after a restart'],
        'infra-migrate': ['Database changes', 'runs once at each update'], 'connector-gateway': ['Business systems', 'asks them for the AI'], 'document-reader': ['Document reader', 'reads PDF and office files'],
        embedder: ['Document search', 'finds documents by their meaning'], clamav: ['Malware scanner', 'checks uploads'], 'llama-cpp': ['Models', 'runs the model on this computer'],
        'llama-rpc-master': ['Cluster', 'one model on several computers'], dynamo: ['Data centre engine', 'for servers with large graphics cards'], asr: ['Speech to text', 'takes dictation'], 'llama-asr': ['Speech model', 'understands speech'],
        prometheus: ['Measurements', 'collects numbers'], grafana: ['Charts', 'shows the numbers'], alertmanager: ['Alarms', 'tells administrators'], node_exporter: ['Computer numbers', 'memory, disk and load'], 'postgres-exporter': ['Database numbers', 'load and size'],
    };
    // This page goes through them, so it is away while one of them starts again.
    const CARRY = ['traefik', 'nettrades-ui', 'langgraph-server', 'keycloak', 'postgres'];

    // What the server found, for a person (Failed in scripts/service-console.py).
    const WHY = {
        unknown: 'This service isn\'t on the server any more.',
        not_now: 'It had changed in the meantime. Look at how it is now.',
        installing: 'An installation or an update is running on the server. Ask for it again when that is done.',
        backup: 'A backup is being made. Ask for it again when that is done.',
        docker: 'Docker couldn\'t do it. What it said is in the server\'s log: “journalctl -u nettrades-service-console”.',
        not_well: 'It started, but didn\'t answer within two minutes. Large models take longer. Otherwise its log on the server says why.',
    };
    const DONE = { restart: 'was started again', start: 'was started', stop: 'was stopped' };
    const DOING = { restart: 'starts again', start: 'starts', stop: 'stops' };
    const LOOKS = { good: '🟢', warn: '🟡', bad: '🔴', '': '⚪' };

    const nameOf = (service) => (Object.hasOwn(SERVICES, service) ? SERVICES[service][0] : service);

    /** How a service is: [word, kind, order]. The lowest order is shown first. */
    function serviceState({ state, health, code }) {
        if (state === 'running') return { unhealthy: ['Does not answer', 'bad', 0], starting: ['Starting', 'warn', 1] }[health] || ['Running', 'good', 3];
        if (state === 'restarting') return ['Fails and starts again', 'bad', 0];
        if (state === 'exited' && code === 0) return ['Finished', '', 4];
        return state === 'exited' ? [`Stopped (code ${code})`, 'bad', 0] : [state === 'paused' ? 'Paused' : 'Not started', 'warn', 2];
    }

    /**
     * The state on this page. A service that should run all the time and has
     * ended without an error was stopped by somebody: that isn't "Finished".
     */
    const stateHere = (s) => (s.state === 'exited' && s.code === 0 && !s.once ? ['Stopped', 'warn', 1] : serviceState(s));

    /**
     * The state with its time, where Docker knows it: since when a service runs or
     * is stopped, but not since when it doesn't answer.
     */
    function wordsOf(s, now) {
        const [word, kind] = stateHere(s);
        const timed = word === 'Running' || word.startsWith('Stopped');
        return `${LOOKS[kind]} ${word} ${timed ? since(s.since, now) : ''}`.trimEnd();
    }

    /** For how long: "for 3 days". '' when Docker doesn't know (its year 1). */
    function since(when, now = Date.now()) {
        const minutes = Math.floor((now - Date.parse(when)) / 60000);
        if (!when || !(Date.parse(when) > 0)) return '';
        for (const [name, size] of [['day', 1440], ['hour', 60], ['minute', 1]]) {
            const n = Math.floor(minutes / size);
            if (n >= 1) return `for ${n} ${name}${n > 1 ? 's' : ''}`;
        }
        return 'for less than a minute';
    }

    /** What the last order did: [text, whether it failed]. */
    function said(result) {
        const name = nameOf(result.service);
        return result.ok ? [`${name} ${DONE[result.what]}.`, false] : [`${name}: ${WHY[result.code] || 'It didn\'t work.'}`, true];
    }

    /** Why it was not done, for a person. */
    function failure(r) {
        const detail = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && detail === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : detail;
    }

    /** What people notice when a service is stopped or started again. */
    function notice(what, service) {
        if (what === 'stop') return 'What needs it stops working until it is started again. Nothing is deleted.';
        return CARRY.includes(service) ? 'This page and the chat are away for a moment. Nothing is deleted.' : 'What needs it waits for a moment. Nothing is deleted.';
    }

    const button = (text, click, look = 'secondary', more = {}) => h('button', { type: 'button', class: `btn btn-${look}`, click, ...more }, text);

    function panel({ call }) {
        let has = null;
        let waiting = null; // the timer, while the server is waited for
        let until = 0; // when the waiting ends
        let asking = null; // what somebody is asked about: { what, service }
        let seen = null; // the result that was shown already
        const inside = h('div', { class: 'backups-inside' });
        const list = h('div', {});
        const status = h('p', { class: 'connections-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const lookAgain = () => {
            clearTimeout(waiting);
            if (Date.now() < until) waiting = setTimeout(() => { if (box.offsetParent) load(); }, LOOK_AGAIN);
        };

        async function order(what, service) {
            const r = await call('POST', '/service-desk/orders', { what, service });
            asking = null;
            until = Date.now() + LOOK_FOR;
            say(r.ok ? '' : `Not done: ${failure(r)}`, !r.ok);
            if (r.ok) take(r.data); else await load();
        }

        async function takeBack() {
            const r = await call('DELETE', '/service-desk/orders');
            if (r.ok) take(r.data); else await load();
            say(r.ok ? 'Taken back.' : `Not done: ${failure(r)}`, !r.ok);
        }

        /** Asks before something stops, also when it comes back at once. */
        function question({ what, service }) {
            const text = notice(what, service);
            const [verb, look] = what === 'stop' ? ['Stop', 'danger'] : ['Restart', 'primary'];
            return h('li', { class: 'connections-row' }, h('span', {}, h('strong', {}, `${verb} ${nameOf(service)}?`), h('small', {}, text)),
                h('span', { class: 'connections-buttons' }, button('Leave it', () => { asking = null; show(); }), button(`${verb} it`, () => order(what, service), look)));
        }

        function row(s, may) {
            if (asking && asking.service === s.service) return question(asking);
            const about = Object.hasOwn(SERVICES, s.service) ? SERVICES[s.service][1] : '';
            const label = (what) => ({ 'aria-label': `${what}: ${nameOf(s.service)}` });
            const first = (what) => () => {
                asking = { what, service: s.service };
                show();
                [...list.querySelectorAll('button')].find((b) => b.textContent === 'Leave it').focus();
            };
            const can = (what) => may && s.may.includes(what);
            return h('li', { class: 'connections-row', 'data-service': s.service },
                h('span', {}, h('strong', {}, nameOf(s.service)), about && h('small', {}, about),
                    h('small', {}, [s.service, s.image, s.restarts > 0 && `failed and started again: ${s.restarts}×`].filter(Boolean).join(' · '))),
                h('span', {}, wordsOf(s)),
                h('span', { class: 'connections-buttons' },
                    can('restart') && button('Restart', first('restart'), 'secondary', label('Restart')),
                    can('start') && button('Start', () => order('start', s.service), 'primary', label('Start')),
                    can('stop') && button('Stop', first('stop'), 'secondary', label('Stop'))));
        }

        function show() {
            const { asked } = has;
            inside.replaceChildren(...[
                (!has.server || has.silent) && h('p', { class: 'connections-look' }, `⚠️ The server ${has.server ? 'doesn\'t say anything about its services any more. This is how they were then' : 'hasn\'t said anything about its services yet'}. It does so within a minute after an installation or an update. If it doesn\'t, look at the server: “systemctl status nettrades-service-console.timer”.`),
                asked && h('div', { class: 'connections-row' },
                    h('span', {}, `⏳ ${nameOf(asked.service)} ${DOING[asked.what]}. Asked for by ${asked.by}. The server comes for it within a minute.`),
                    has.may_change && button('Take it back', takeBack)),
            ].filter(Boolean));
            const may = has.may_change && !asked;
            const order = (s) => stateHere(s)[2];
            const sorted = [...has.services].sort((a, b) => order(a) - order(b) || nameOf(a.service).localeCompare(nameOf(b.service)));
            list.replaceChildren(h('ul', { class: 'connections-list' }, sorted.map((s) => row(s, may))));
        }

        function take(data) {
            has = data;
            const id = data.result ? data.result.id : '';
            if (seen !== null && id !== seen && data.result) say(...said(data.result));
            seen = id;
            show();
            clearTimeout(waiting);
            if (data.asked || !data.server || data.services.some((s) => stateHere(s)[0] === 'Starting')) lookAgain();
        }

        async function load() {
            const waits = has && has.asked;
            const r = await call('GET', '/service-desk');
            if (r.ok) return take(r.data);
            if (waits && !(r.status >= 400 && r.status < 500)) {
                inside.replaceChildren(h('p', {}, '⏳ The Coordinator doesn\'t answer at the moment, because a service starts again. This page looks by itself until it is back.'));
                return lookAgain();
            }
            return inside.replaceChildren(h('p', { class: 'failed' }, failure(r)));
        }

        async function refresh() {
            until = Date.now() + LOOK_FOR;
            asking = null;
            say('');
            await load();
        }

        const box = h('section', { class: 'connections-admin services-admin card' },
            h('h3', {}, 'Services'),
            h('p', { class: 'connections-hint' }, 'The programs that make up the Coordinator, those that need you first. The most important ones can only be restarted: without them, nobody could reach this page to start them again.'),
            inside, list, status);
        box.refresh = refresh;
        return box;
    }

    const api = { SERVICES, WHY, nameOf, notice, panel, said, serviceState, since, stateHere, wordsOf };
    root.ServicesAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
