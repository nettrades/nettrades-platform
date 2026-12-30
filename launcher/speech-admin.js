// =============================================================================
// FILE: launcher/speech-admin.js
// PURPOSE:
//   The model of the speech service (#779), on the page Voice & Speech of the
//   Coordinator's admin console: which one it uses, and which others there are,
//   with their languages, size and licence.
//     SpeechAdmin.panel({ call })
//   It is the program of the models page that gets the files and starts the
//   service with them (models-admin.js, src/core/model_store.py), so progress
//   and reasons look the same here. The present model goes on working until the
//   new one is here.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, ModelsAdmin */

(function (root) {
    'use strict';

    const { button, failure, progress, said, size, waits, LOOK_AGAIN, LOOK_FOR, KEEP_FREE } = typeof ModelsAdmin === 'undefined' ? require('./models-admin') : ModelsAdmin;

    function panel({ call }) {
        let has = null;
        let waiting = null; // the timer, while the server is waited for
        let until = 0; // when the waiting ends
        let asking = ''; // the model that somebody is asked about
        let seen = null; // the result and the model that were shown already
        const inside = h('div', { class: 'backups-inside' });
        const status = h('p', { class: 'connections-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };

        async function order(body) {
            asking = '';
            until = Date.now() + LOOK_FOR;
            const r = await call('POST', '/model-store/orders', body);
            say(r.ok ? '' : `Not done: ${failure(r)}`, !r.ok);
            if (r.ok) take(r.data); else await load();
        }

        async function takeBack() {
            const r = await call('DELETE', '/model-store/orders');
            if (r.ok) take(r.data); else await load();
            say(r.ok ? 'Taken back.' : `Not done: ${failure(r)}`, !r.ok);
        }

        function row(m, may) {
            const { free_bytes: free, speech } = has.report;
            const used = m.id === speech.model;
            const about = [h('strong', {}, m.name), h('small', {}, m.about), h('small', {}, `Languages: ${m.languages}`), h('small', {}, [size(m.bytes), m.licence, m.maker, m.here && !used && 'on the server already'].filter(Boolean).join(' · '))];
            if (used) return h('li', { class: 'connections-row' }, h('span', {}, about), h('span', {}, '✅ In use'));
            if (asking === m.id) {
                return h('li', { class: 'connections-row' }, h('span', {}, h('strong', {}, `Use ${m.name}?`),
                    h('small', {}, `${m.here ? '' : `The server downloads ${size(m.bytes)} first, and the present model goes on working. `}Then the microphone of the chat rests for about a minute.`)),
                h('span', { class: 'connections-buttons' }, button('Not now', () => { asking = ''; show(); }), button('Use it', () => order({ what: 'speech', model: m.id }), 'primary')));
            }
            const room = m.here || free - m.bytes > KEEP_FREE;
            return h('li', { class: 'connections-row' }, h('span', {}, about),
                may && (room ? button('Use this one', () => { asking = m.id; show(); [...inside.querySelectorAll('button')].find((b) => b.textContent === 'Not now').focus(); }) : h('small', {}, 'No room on the disk')));
        }

        function show() {
            const { report, asked } = has;
            if (!has.server || has.silent) {
                inside.replaceChildren(h('p', { class: 'connections-look' }, `⚠️ The server ${has.server ? 'doesn\'t say anything about its models any more' : 'hasn\'t said anything about its models yet'}. It does so within a minute after an installation or an update. If it doesn't, look at the server: “systemctl status nettrades-model-console.timer”.`));
                return;
            }
            const { speech, download } = report;
            if (!speech.on) {
                inside.replaceChildren(h('p', { class: 'connections-hint' }, 'Speech to text is turned off. To turn it on, run this on the server: ./scripts/nettrades modules add speech'));
                return;
            }
            const may = has.may_change && !asked && !download;
            inside.replaceChildren(...[
                asked && waits(has, takeBack),
                download && progress(download, has.may_change && !asked, order),
                !speech.model && h('p', {}, `It uses a file that somebody chose on the server: ${speech.file}`),
                h('ul', { class: 'connections-list' }, speech.models.map((m) => row(m, may))),
                h('p', { class: 'connections-hint' }, 'From Hugging Face, or from ModelScope when that fails and has it. Each file has a fixed checksum. Nothing is downloaded unless you ask for it here. A model that isn\'t used any more can be deleted under Models on the server.'),
            ].filter(Boolean));
        }

        function take(data) {
            clearTimeout(waiting);
            has = data;
            const now = { id: data.result ? data.result.id : '', model: data.report && data.report.speech.model };
            if (seen && now.id !== seen.id && data.result && !data.result.ok) say(...said(data.result));
            const uses = data.report && data.report.speech.models.find((m) => m.id === now.model);
            if (seen && now.model !== seen.model && uses) say(`The microphone of the chat uses ${uses.name} now.`);
            seen = now;
            show();
            const { download } = data.report || {};
            const busy = data.asked || !data.server || (download && ['runs', 'starts'].includes(download.state));
            if (busy && Date.now() < until) waiting = setTimeout(() => { if (box.offsetParent) load(); }, LOOK_AGAIN);
        }

        async function load() {
            const r = await call('GET', '/model-store');
            if (r.ok) take(r.data);
            else inside.replaceChildren(h('p', { class: 'failed' }, failure(r)));
        }

        function refresh() {
            until = Date.now() + LOOK_FOR;
            asking = '';
            say('');
            return load();
        }

        const box = h('section', { class: 'connections-admin speech-admin card' },
            h('h3', {}, 'The model that listens'),
            h('p', { class: 'connections-hint' }, 'It turns recordings into text on this server. No recording leaves it.'),
            inside, status);
        box.refresh = refresh;
        return box;
    }

    const api = { panel };
    root.SpeechAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
