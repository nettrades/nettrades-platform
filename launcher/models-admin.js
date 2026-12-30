// =============================================================================
// FILE: launcher/models-admin.js
// PURPOSE:
//   The models on the Coordinator's server (#617, src/core/model_store.py):
//   which are there and who uses them, download one of the catalogue or one that
//   a search on Hugging Face found, pause it and go on, and delete one. For the
//   Launcher (Organisation) and the Coordinator's admin console:
//     ModelsAdmin.panel({ call })
//   The page of the speech service (speech-admin.js) shows the same download.
//   A program on the server does the work and comes for an order once a minute,
//   so the page says what waits and looks again until it is done. It looks as
//   the connections do (connections-admin.css). The image of the web pages holds
//   a copy of this file and dom.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const LOOK_AGAIN = 5000; // ms, while the server is waited for
    const LOOK_FOR_ANSWER = 2000; // and when somebody searches
    // A page that nobody uses stops asking, so the person is signed out in time.
    const LOOK_FOR = 15 * 60 * 1000;
    const KEEP_FREE = 5 * 1024 ** 3; // for the databases, as in scripts/model-console.py
    // Room for the conversations, as in src/core/cluster_models.py.
    const NEEDS = 1.15;

    // What the server found, for a person (Failed in scripts/model-console.py).
    const WHY = {
        away: 'Neither Hugging Face nor ModelScope could be reached, or the line broke again and again. What is there is kept. If this server has no internet, copy the file into the folder below.',
        full: 'The disk of the server hasn\'t enough room. 5 GB always stay free for the databases. Delete a model or make room, and go on.',
        not_the_same: 'What came isn\'t the file that was checked for the catalogue, so it was thrown away. Go on begins again.',
        name_taken: 'There is another file with this name on the server. It was left as it is.',
        complete: 'It was complete already.',
        busy: 'Another model is being downloaded.',
        no_download: 'Nothing is being downloaded any more.',
        not_there: 'It isn\'t on the server any more.',
        in_use: 'It is in use, so it was left there.',
        speech_fails: 'The speech service didn\'t work with this model, so it got its old one back. Its log on the server says why: “docker logs llama-asr”.',
        unknown_model: 'It isn\'t there any more, neither in the catalogue nor on Hugging Face.',
        no_search: 'Hugging Face didn\'t answer the question. If this server has no internet, copy the file into the folder above.',
        needs_account: 'Its maker gives it only to people with an account on Hugging Face. Download it there, and copy the file into the folder above.',
    };
    const USES = { engine: 'the server\'s own engine', speech: 'speech recognition' };

    /** Why it was not done, for a person. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
    }

    const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`);

    /** How long it takes, as somebody would say it. */
    function left(going) {
        if (!going.speed) return '';
        const minutes = (going.size - going.bytes) / going.speed / 60;
        if (minutes < 1) return 'less than a minute left';
        return minutes < 90 ? `about ${Math.round(minutes)} min left` : `about ${Math.round(minutes / 60)} hours left`;
    }

    /** What needs a model: [text, ...], empty when it can go. */
    const uses = (m) => [...(m.cluster ? [`the cluster ${m.cluster}`] : []), ...m.used_by.map((u) => USES[u] || u)];

    /** What the last order did: [text, whether it failed], or null when the page shows it anyway. */
    function said(result) {
        if (!result.ok) return [`Not done. ${WHY[result.code] || 'It didn\'t work.'}${result.detail ? ` (${result.detail})` : ''}`, true];
        return { cancel: ['The download is cancelled.', false], delete: [`${result.model} is deleted.`, false] }[result.what] || null;
    }

    /**
     * Where a model fits: the graphics cards of one computer, or of several
     * together in a cluster. nodes: from GET /nodes. '' when no computer is known.
     */
    function fits(bytes, nodes) {
        const needs = bytes * NEEDS;
        const has = nodes.filter((n) => n.role === 'rpc_worker').map((n) => (n.vram_total_mb || 0) * 1024 * 1024).filter(Boolean);
        if (!has.length) return '';
        const all = has.reduce((a, b) => a + b, 0);
        if (Math.max(...has) >= needs) return 'fits one of your GPU workers';
        return all >= needs ? 'fits a cluster of your GPU workers' : `needs ${size(needs)}; your GPU workers have ${size(all)} together`;
    }

    const DOING = { search: 'It searches for', files: 'It looks at', get: 'It downloads', pause: 'The download is paused', go_on: 'The download goes on', cancel: 'The download is cancelled', delete: 'It deletes', speech: 'The speech service gets the model' };
    const STATES = { runs: '⬇️ Downloading', paused: '⏸️ Paused:', starts: '⏳ The speech service starts with' };
    const ASKS = ['search', 'files']; // somebody waits for the answer

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);

    /** The download, with its buttons when may. The speech page shows it too. */
    function progress(download, may, order) {
        const { state } = download;
        const part = Math.floor((100 * download.bytes) / download.size);
        const runs = state === 'runs';
        const about = [`${size(download.bytes)} of ${size(download.size)}`, runs && download.speed && `${size(download.speed)}/s`, runs && left(download)].filter(Boolean).join(' · ');
        const what = STATES[state] || (download.code === 'speech_fails' ? '⚠️ Not in use:' : '⚠️ Not downloaded:');
        return h('div', { class: 'connections-row' },
            h('span', {}, h('strong', { class: state === 'failed' ? 'connections-look' : '' }, `${what} ${download.name}`),
                h('progress', { max: 100, value: part, 'aria-label': `${download.name}: ${part} %` }),
                h('small', {}, about),
                state === 'failed' && h('small', { class: 'failed' }, `${WHY[download.code] || 'It didn\'t work.'}${download.detail ? ` (${download.detail})` : ''}`)),
            may && state !== 'starts' && h('span', { class: 'connections-buttons' }, runs ? button('Pause', () => order({ what: 'pause' })) : button('Go on', () => order({ what: 'go_on' }), 'primary'), button('Cancel it', () => order({ what: 'cancel' }))));
    }

    /** The order that the server hasn't come for. */
    function waits({ asked, report, may_change: may }, takeBack) {
        const known = [...report.catalogue, ...report.speech.models].find((m) => m.id === asked.model);
        const named = asked.words ? ` “${asked.words}”` : asked.model ? ` ${(known || { name: asked.model }).name}` : '';
        return h('div', { class: 'connections-row' }, h('span', {}, `⏳ ${DOING[asked.what]}${named}. Asked for by ${asked.by}. ${ASKS.includes(asked.what) ? 'The first answer can take a minute, the next ones a few seconds.' : 'The server comes for it within a minute.'}`), may && button('Take it back', takeBack));
    }

    function panel({ call }) {
        let has = null;
        let nodes = [];
        let waiting = null; // the timer, while the server is waited for
        let until = 0; // when the waiting ends
        let asking = ''; // the file that somebody is asked about
        let seen = null; // the result that was shown already
        let hits = null; // the last search: { words, found }
        let versions = null; // of one of them: { model, licence, files }
        const inside = h('div', { class: 'backups-inside' });
        const list = h('div', {});
        const offer = h('div', {});
        const answers = h('div', { 'aria-live': 'polite' });
        const field = h('input', { type: 'search', maxlength: 100, 'aria-label': 'Search on Hugging Face', placeholder: 'For example: code, or the name of a model' });
        const finder = h('form', { class: 'connections-row models-search', hidden: '', submit: (e) => { e.preventDefault(); find(); } }, h('span', {}, field), h('button', { type: 'submit', class: 'btn btn-secondary' }, 'Search'));
        const more = h('div', {}, h('h4', {}, 'Other models'),
            h('p', { class: 'connections-hint' }, 'Search Hugging Face (United States) for models in the format GGUF. The server sends it the words that you type here, and only when you press Search. NETTRADES hasn\'t tried these models; look at the licence before you use one.'),
            finder, answers);
        const status = h('p', { class: 'connections-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };

        async function order(body) {
            const r = await call('POST', '/model-store/orders', body);
            asking = '';
            until = Date.now() + LOOK_FOR;
            say(r.ok ? '' : `Not done: ${failure(r)}`, !r.ok);
            if (r.ok) take(r.data); else await load();
        }

        async function takeBack() {
            const r = await call('DELETE', '/model-store/orders');
            if (r.ok) take(r.data); else await load();
            say(r.ok ? 'Taken back.' : `Not done: ${failure(r)}`, !r.ok);
        }

        function row(m, may) {
            const used = uses(m);
            const known = has.report.catalogue.find((c) => c.sha256 === m.sha256);
            if (asking === m.file) {
                return h('li', { class: 'connections-row' }, h('span', {}, h('strong', {}, `Delete ${m.file}?`),
                    h('small', {}, known ? 'It can be downloaded again.' : 'It isn\'t in the catalogue, so it can\'t be downloaded here again.')),
                h('span', { class: 'connections-buttons' }, button('Keep it', () => { asking = ''; show(); }), button('Delete it', () => order({ what: 'delete', model: m.file }), 'danger')));
            }
            const check = known ? `✅ checked: ${known.name}` : m.sha256 ? `SHA-256 ${m.sha256}` : m.files > 1 ? `${m.files} files` : 'its checksum is being worked out';
            return h('li', { class: 'connections-row' },
                h('span', {}, h('strong', {}, m.file), h('small', {}, `${size(m.bytes)} · ${check}`), used.length > 0 && h('small', {}, `Used by ${used.join(' and ')}`)),
                may && !used.length && button('Delete', () => { asking = m.file; show(); [...list.querySelectorAll('button')].find((b) => b.textContent === 'Keep it').focus(); }));
        }

        function offered(may) {
            const { report } = has;
            const there = new Set(report.models.map((m) => m.file));
            return report.catalogue.filter((m) => !there.has(m.file)).map((m) => {
                const room = report.free_bytes - m.bytes > KEEP_FREE;
                return h('li', { class: 'connections-row' },
                    h('span', {}, h('strong', {}, `${m.name} (${m.quant})`), h('small', {}, m.about),
                        h('small', {}, [size(m.bytes), m.licence, m.maker, fits(m.bytes, nodes)].filter(Boolean).join(' · '))),
                    may && (room ? button('Download', () => order({ what: 'get', model: m.id })) : h('small', {}, 'No room on the disk')));
            });
        }

        function show() {
            const { report, asked } = has;
            if (!has.server || has.silent) {
                inside.replaceChildren(h('p', { class: 'connections-look' }, `⚠️ The server ${has.server ? 'doesn\'t say anything about its models any more' : 'hasn\'t said anything about its models yet'}. It does so within a minute after an installation or an update. If it doesn\'t, look at the server: “systemctl status nettrades-model-console.timer”.`));
                if (!has.server) return;
            } else {
                inside.replaceChildren();
            }
            const may = has.may_change && !asked;
            if (asked) inside.append(waits(has, takeBack));
            if (report.download) inside.append(progress(report.download, may, order));
            list.replaceChildren(h('h4', {}, 'On the server'),
                report.models.length ? h('ul', { class: 'connections-list' }, report.models.map((m) => row(m, may))) : h('p', { class: 'connections-hint' }, 'None yet. Download one below.'),
                h('p', { class: 'connections-hint' }, `${size(report.free_bytes)} are free. A GGUF file that you copy into ${report.folder} appears here by itself.`));
            const known = offered(may && !report.download);
            offer.replaceChildren(...(known.length ? [h('h4', {}, 'In the catalogue'), h('p', { class: 'connections-hint' }, 'From Hugging Face, or from ModelScope when that fails. Each file has a fixed checksum. Nothing is downloaded unless you ask for it here.'), h('ul', { class: 'connections-list' }, known)] : []));
            finder.hidden = !has.may_change;
            finder.querySelector('button').disabled = !may;
            more.hidden = !has.may_change && !hits && !versions;
            answers.replaceChildren(...found(may).filter(Boolean));
        }

        async function find() {
            const words = field.value.trim();
            if (words) await order({ what: 'search', words });
        }

        /** What a search brought: models, or the versions of one of them. */
        function found(may) {
            const { report } = has;
            if (versions) {
                const there = new Set(report.models.map((m) => m.file));
                return [hits && button('Back to the list', () => { versions = null; show(); }), h('h4', {}, versions.model),
                    h('p', { class: 'connections-hint' }, `Licence: ${versions.licence || 'not said. Look at its page on Hugging Face first'}. A smaller version needs less memory and answers a little worse.`),
                    versions.files.length ? h('ul', { class: 'connections-list' }, versions.files.map((f) => {
                        const room = report.free_bytes - f.bytes > KEEP_FREE;
                        const no = there.has(f.file) ? 'A file with this name is on the server' : room ? '' : 'No room on the disk';
                        return h('li', { class: 'connections-row' }, h('span', {}, h('strong', {}, f.file), h('small', {}, [size(f.bytes), fits(f.bytes, nodes)].filter(Boolean).join(' · '))),
                            no ? h('small', {}, no) : may && !report.download && button('Download', () => order({ what: 'get', model: `${versions.model}/${f.file}` })));
                    })) : h('p', {}, 'It has no version that is one file. Models in several files can be copied into the folder above.')];
            }
            if (!hits) return [];
            return [hits.found.length ? h('ul', { class: 'connections-list' }, hits.found.map((m) => h('li', { class: 'connections-row' },
                h('span', {}, h('strong', {}, m.repo), h('small', {}, [`${m.downloads.toLocaleString('en')} downloads`, m.licence && `licence ${m.licence}`].filter(Boolean).join(' · '))),
                may && button('Show versions', () => order({ what: 'files', model: m.repo }))))) : h('p', {}, `Nothing found for “${hits.words}”. Try fewer words.`)];
        }

        function take(data) {
            clearTimeout(waiting);
            has = data;
            const id = data.result ? data.result.id : '';
            const isNew = seen !== null && id !== seen && data.result;
            const news = isNew ? said(data.result) : null;
            seen = id;
            if (isNew && data.result.ok) {
                if (data.result.what === 'search') [hits, versions] = [data.result, null];
                if (data.result.what === 'files') versions = data.result;
            }
            if (news) say(...news);
            show();
            const busy = data.asked || !data.server || (data.report.download && ['runs', 'starts'].includes(data.report.download.state)) || data.report.models.some((m) => m.files === 1 && !m.sha256);
            const every = data.asked && ASKS.includes(data.asked.what) ? LOOK_FOR_ANSWER : LOOK_AGAIN;
            if (busy && Date.now() < until) waiting = setTimeout(() => { if (box.offsetParent) load(); }, every);
        }

        async function load() {
            const r = await call('GET', '/model-store');
            if (r.ok) take(r.data);
            else inside.replaceChildren(h('p', { class: 'failed' }, failure(r)));
        }

        async function refresh() {
            until = Date.now() + LOOK_FOR;
            asking = '';
            say('');
            const r = await call('GET', '/nodes');
            nodes = r.ok ? r.data.nodes : []; // without them it only says less
            await load();
        }

        const box = h('section', { class: 'connections-admin models-admin card' },
            h('h3', {}, 'Models on the server'),
            h('p', { class: 'connections-hint' }, 'A cluster, and the server\'s own engine, load their model from here.'),
            inside, status, list, offer, more);
        box.refresh = refresh;
        return box;
    }

    const api = { WHY, LOOK_AGAIN, LOOK_FOR, KEEP_FREE, button, failure, fits, left, panel, progress, said, size, uses, waits };
    root.ModelsAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
