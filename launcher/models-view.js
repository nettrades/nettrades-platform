// =============================================================================
// FILE: launcher/models-view.js
// PURPOSE:
//   What a person sees of the models: the Models screen, and the bar at the
//   bottom of the window that shows downloads on every screen. What is shown
//   comes from models-store.js, and every button goes back to it.
//
//   The screen answers three questions, in this order: which models are on
//   this computer, which one should I get, and will it run here. The rest
//   (version, memory, licence, checksum) is behind "Details".
//
//   Everything that comes from a file name, a site or the NODE is inserted
//   with textContent. Rows are kept and changed in place, so the focus and
//   what a person opened stay while a download goes on.
//
//   index.html loads this as a plain script (ModelsView), the tests of its
//   words and figures with require.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    const DownloadSites = root.DownloadSites || require('./download-sites');
    const ModelsStore = root.ModelsStore || require('./models-store');
    const ModelSettings = root.ModelSettings || require('./model-settings');

    const KB = 1024;
    const MB = 1024 * KB;
    const GB = 1024 * MB;
    // Deleting more than this of an unfinished download is asked about first.
    const ASK_ABOVE = 200 * MB;
    const LEVELS = ['well', 'unknown', 'tight', 'slow', 'large'];

    // ─── Words and figures ───────────────────────────────────────────────────

    const label = (site) => DownloadSites.siteLabel(site);

    /** 13.4 GB, 508 MB. */
    function sizeText(bytes) {
        if (!(bytes >= 0)) return 'size not known';
        if (bytes >= GB) return `${(bytes / GB).toFixed(1)} GB`;
        return bytes >= MB ? `${Math.round(bytes / MB)} MB` : 'less than 1 MB';
    }

    /** 85 MB/s, 1.5 MB/s, 640 KB/s; nothing when nothing arrives. */
    function speedText(perSecond) {
        if (!(perSecond >= KB)) return '';
        if (perSecond < MB) return `${Math.round(perSecond / KB)} KB/s`;
        return `${perSecond < 10 * MB ? (perSecond / MB).toFixed(1) : Math.round(perSecond / MB)} MB/s`;
    }

    /** About how long the rest takes; nothing when that can't be said. */
    function leftText(bytes, perSecond) {
        if (!(bytes >= 0) || !(perSecond >= KB)) return '';
        const seconds = bytes / perSecond;
        if (seconds < 55) return 'less than a minute left';
        const minutes = Math.round(seconds / 60);
        if (minutes < 60) return `about ${count(minutes, 'minute')} left`;
        // Nobody needs "3 hours and 17 minutes".
        const rounded = Math.round(minutes / 10) * 10;
        const hours = Math.floor(rounded / 60);
        if (hours >= 24) return 'more than a day left';
        return `about ${count(hours, 'hour')}${rounded % 60 ? ` ${rounded % 60} minutes` : ''} left`;
    }

    // As in first-run.js: 1 GB stays free. What isn't known stops nothing.
    const hasRoom = (size, free) => !(free >= 0) || !(size > 0) || size + GB <= free;

    const count = (n, what) => `${n} ${what}${n === 1 ? '' : 's'}`;

    /** How far a download is, from 0 to 100, or null when the size isn't known. */
    function percent(job) {
        return job && job.total_bytes > 0 ? Math.min(100, Math.floor((100 * job.downloaded_bytes) / job.total_bytes)) : null;
    }

    /** What a download is doing, in words. p is what store.progressOf() says. */
    function progressText({ is, job, error }) {
        if (is === 'starting') return 'Starting…';
        const part = !job ? '' : job.total_bytes > 0
            ? `${sizeText(job.downloaded_bytes)} of ${sizeText(job.total_bytes)}` : sizeText(job.downloaded_bytes);
        if (is === 'failed') {
            const kept = job && job.resumable && job.downloaded_bytes > 0;
            return `The download ${job ? 'stopped' : 'did not start'}: ${sentence(error)}${kept ? ` ${part} are here and stay.` : ''}`;
        }
        if (is === 'paused') return `Paused · ${part}`;
        if (is !== 'running') return '';
        if (job.phase === 'connecting') return job.site ? `Connecting to ${label(job.site)}…` : 'Connecting…';
        if (job.phase === 'checking') return 'Checking what is already here…';
        if (job.phase === 'waiting') return `The connection was lost, trying again · ${part}`;
        return [part, speedText(job.bytes_per_second), leftText(job.total_bytes - job.downloaded_bytes, job.bytes_per_second)].filter(Boolean).join(' · ');
    }

    const capital = (text) => (text ? text[0].toUpperCase() + text.slice(1) : '');

    /** A reason as a sentence: with a capital letter, and one full stop. */
    function sentence(text) {
        const t = String(text || 'unknown error').trim();
        return `${capital(t)}${/[.!?]$/.test(t) ? '' : '.'}`;
    }

    /** Who made a model and under which licence: "Google (United States), licence Apache-2.0". */
    const modelBy = (e) => [e.maker, e.licence && `licence ${e.licence}`].filter(Boolean).join(', ');

    /** Whether an entry has every word a person typed, in its name, maker or description. */
    function matches(entry, words) {
        const text = `${entry.name} ${entry.maker || ''} ${entry.about || ''} ${entry.filename}`.toLowerCase();
        return words.toLowerCase().split(/\s+/).every((w) => text.includes(w));
    }

    /** Our models in the order to offer them: the best for this computer first. */
    function inOrder(entries, recommended) {
        const rank = (e) => LEVELS.indexOf((e.suit && e.suit.level) || 'unknown');
        const of = (e) => entries.indexOf(e); // the catalogue goes from the simplest to the best
        return [...entries].sort((a, b) => (b.id === recommended) - (a.id === recommended)
            || rank(a) - rank(b) || (b.recommended !== false) - (a.recommended !== false) || of(b) - of(a));
    }

    // ─── Elements ────────────────────────────────────────────────────────────

    /** An element with a class; what follows is what is in it. A string is set as text. */
    function el(tag, className, ...inside) {
        const e = document.createElement(tag);
        if (className) e.className = className;
        e.append(...inside.filter((x) => x !== null && x !== undefined && x !== ''));
        return e;
    }

    function button(text, className, onClick, title) {
        const b = el('button', `btn ${className}`, text);
        b.type = 'button';
        if (title) b.title = title;
        b.addEventListener('click', onClick);
        return b;
    }

    const setText = (e, text) => { if (e.textContent !== text) e.textContent = text; };
    const show = (e, yes) => { e.hidden = !yes; };

    /**
     * Buttons that change with a state: the same key keeps them, so a button
     * a person is about to press stays where it is. When the one with the
     * focus goes, the first new one gets it.
     */
    function setButtons(box, key, make) {
        if (box.dataset.key === key) return;
        const focused = box.contains(document.activeElement);
        box.dataset.key = key;
        box.replaceChildren(...make().filter(Boolean));
        if (focused && box.firstElementChild) box.firstElementChild.focus();
    }

    /** One row for each item, in this order. A row that is still there is changed, not replaced. */
    function rows(list, items, keyOf, make) {
        const known = list.known || (list.known = new Map());
        const now = items.map(keyOf);
        for (const [key, row] of known) if (!now.includes(key)) { row.remove(); known.delete(key); }
        items.forEach((item, i) => {
            if (!known.has(now[i])) known.set(now[i], make(item));
            const row = known.get(now[i]);
            row.draw(item);
            if (list.children[i] !== row) list.insertBefore(row, list.children[i] || null);
        });
    }

    // ─── A download ──────────────────────────────────────────────────────────

    /**
     * How far a download is, with what can be done about it: the same in the
     * row of a model, in the bar and in the welcome. draw(p) brings it up to
     * date with what store.progressOf() says.
     */
    function track(store, filename, name) {
        const fill = el('div', 'track-fill');
        const line = el('div', 'track-line', fill);
        const text = el('p', 'track-text');
        const buttons = el('div', 'track-buttons');
        const box = el('div', 'track', line, el('div', 'track-foot', text, buttons));
        let asks = false; // whether to delete what has arrived
        line.setAttribute('role', 'progressbar');
        line.setAttribute('aria-label', `Download of ${name}`);

        const now = () => store.progressOf(filename);
        const ask = (yes) => { asks = yes; box.draw(now()); };
        const cancel = () => (now().job && now().job.downloaded_bytes > ASK_ABOVE ? ask(true) : drop());
        const drop = () => { asks = false; const { job } = now(); return job ? store.cancel(job) : store.seen(filename); };

        box.draw = (p) => {
            const at = percent(p.job);
            box.dataset.is = p.is;
            fill.style.width = `${at || 0}%`;
            line.classList.toggle('moving', p.is === 'running' && at === null);
            if (at === null) line.removeAttribute('aria-valuenow');
            else line.setAttribute('aria-valuenow', String(at));
            const busy = p.is === 'running' || p.is === 'paused' || p.is === 'failed';
            if (!busy) asks = false;
            setText(text, asks ? `Delete the ${sizeText(p.job.downloaded_bytes)} that have arrived?` : progressText(p));
            setButtons(buttons, [p.is, p.next, !!(p.job && p.job.resumable), asks].join(), () => {
                if (asks) return [button('Delete', 'btn-danger', drop), button('Keep', 'btn-secondary', () => ask(false))];
                const more = p.job && p.job.resumable;
                switch (p.is) {
                case 'running': return [more && button('Pause', 'btn-secondary', () => store.pause(now().job)), button('Cancel', 'btn-secondary', cancel)];
                case 'paused': return [button('Continue', 'btn-primary', () => store.resume(now().job)), button('Cancel', 'btn-secondary', cancel)];
                case 'failed': return [
                    p.next && button(`Try ${label(p.next)}`, 'btn-primary', () => store.tryFrom(filename, p.next), 'The same file, with the same SHA-256'),
                    more && button(p.next ? 'Try again here' : 'Try again', p.next ? 'btn-secondary' : 'btn-primary', () => store.resume(now().job)),
                    button(p.job ? 'Cancel' : 'Close', 'btn-secondary', cancel)];
                default: return [];
                }
            });
        };
        return box;
    }

    // ─── The rows of the lists ───────────────────────────────────────────────

    /** A row: a name with what is worth knowing about it, its buttons, and what opens below. */
    function row(className) {
        const parts = {
            name: el('span', 'model-name'), tag: el('span', 'model-tag'),
            about: el('p', 'model-about'), facts: el('p', 'model-facts'), fit: el('span', 'model-fit'), more: el('span'),
            buttons: el('div', 'model-buttons'), problem: el('p', 'model-problem'), below: el('div', 'model-below'),
        };
        parts.facts.append(parts.fit, parts.more);
        const li = el('li', `model-row ${className}`,
            el('div', 'model-top', el('div', 'model-words', el('div', 'model-head', parts.name, parts.tag), parts.about, parts.facts), parts.buttons),
            parts.problem, parts.below);
        for (const part of [parts.tag, parts.about, parts.problem]) show(part, false);
        parts.problem.setAttribute('role', 'alert');
        return Object.assign(li, { parts });
    }

    const put = (e, text) => { setText(e, text || ''); show(e, !!text); };

    function facts(parts, suit, more) {
        parts.fit.dataset.level = suit ? suit.level : 'unknown';
        setText(parts.fit, suit ? suit.text : '');
        setText(parts.more, more.filter(Boolean).map((t) => ` · ${t}`).join('').slice(suit ? 0 : 3));
    }

    /** "Details" and what it opens. lines: [[what, text]]. */
    function details(li, name, make) {
        const box = el('div', 'model-details');
        const toggle = button('Details', 'btn-plain', () => {
            const open = toggle.getAttribute('aria-expanded') !== 'true';
            toggle.setAttribute('aria-expanded', String(open));
            if (open) box.replaceChildren(...make());
            show(box, open);
        });
        toggle.setAttribute('aria-expanded', 'false');
        toggle.setAttribute('aria-label', `Details of ${name}`);
        show(box, false);
        li.parts.below.append(box);
        let shown = '';
        return {
            toggle,
            /** Brings what is open up to date, when what it depends on has changed. */
            redraw(...from) {
                const key = JSON.stringify(from);
                if (key === shown) return;
                shown = key;
                if (!box.hidden) box.replaceChildren(...make());
            },
        };
    }

    function table(lines) {
        const dl = el('dl', 'model-table');
        for (const [what, text] of lines) if (text) dl.append(el('dt', '', what), el('dd', '', text));
        return dl;
    }

    const REFUSED = 'Your organisation chooses the models for this computer, and this one isn\'t among them.';
    const madeBy = (m) => [['Made by', m.maker], ['Licence', m.licence]];
    const version = (m) => [m.quant, m.version].filter(Boolean).join(': ');
    const check = (sha256) => (sha256 ? `SHA-256 ${sha256}. A file that is different is refused.` : '');

    /** A model on this computer. */
    function modelRow(store, does, first) {
        const li = row('model-here');
        const { parts } = li;
        li.dataset.file = first.id;
        let m = first;
        const question = el('div', 'model-question');
        const settings = el('div', 'model-settings');
        show(question, false);
        show(settings, false);
        const more = details(li, first.name, () => [
            table([['Version', version(m)], ['Memory', m.suit && m.suit.memory], ['Right now', runs() ? '' : m.message], ...madeBy(m), ['File', m.id]]),
            el('div', 'model-actions',
                runs() || m.allowed === false ? null : button('Start without a chat', 'btn-secondary', start, 'For programs that use this computer\'s models'),
                m.allowed === false ? null : button('Settings', 'btn-secondary', change),
                button('Delete from this computer', 'btn-secondary', () => ask(true))),
        ]);
        parts.below.append(question, settings);
        const runs = () => store.state.loaded === m.id;

        async function start() {
            put(parts.problem, '');
            const r = await store.start(m.id);
            if (!r.success) put(parts.problem, `It did not start: ${sentence(r.error)}`);
        }
        function change() {
            show(settings, true);
            return ModelSettings.open({
                box: settings, file: m.id, name: m.name, call: store.call,
                saved: async () => { await store.refreshModels(); return m; },
                close: () => { show(settings, false); more.toggle.focus(); },
            });
        }
        /** Asks whether to delete it, or ends the question. */
        function ask(yes) {
            show(question, yes);
            if (!yes) return;
            const no = button('Keep', 'btn-secondary', () => { ask(false); more.toggle.focus(); });
            question.replaceChildren(
                el('p', '', `Delete ${m.name}? ${runs() ? 'It is stopped first. ' : ''}${sizeText(m.size_bytes)} become free, and you can download it again later.`),
                el('div', 'model-actions', button('Delete', 'btn-danger', remove), no));
            no.focus(); // the answer that changes nothing
        }
        async function remove() {
            ask(false);
            put(parts.problem, '');
            const r = await store.remove(m.id);
            if (!r.success) put(parts.problem, `It was not deleted: ${sentence(r.error)}`);
        }

        li.draw = (model) => {
            m = model;
            const { loaded, starting } = store.state;
            const is = starting === m.id ? 'starting' : loaded === m.id ? 'running' : m.allowed === false ? 'refused' : 'ready';
            li.dataset.is = is;
            setText(parts.name, m.name);
            put(parts.tag, { starting: 'Starting…', running: 'Running', refused: 'Not allowed' }[is]);
            put(parts.about, is === 'refused' ? REFUSED : '');
            facts(parts, m.suit, [sizeText(m.size_bytes)]);
            setButtons(parts.buttons, is, () => [
                is !== 'refused' && button('Chat', 'btn-primary', () => does.chat(m.id)),
                is === 'running' && button('Stop', 'btn-secondary', () => store.stop(), 'Its memory is free then. The next message starts it again.'),
                more.toggle]);
            for (const b of parts.buttons.children) if (b !== more.toggle) b.disabled = is === 'starting';
            more.redraw(is, m.message, m.suit);
        };
        return li;
    }

    /** What a row to download from has on its right side, and the download below it. suit() says how well it runs here. */
    function downloadPart(store, does, li, item, size, suit) {
        const line = track(store, item.filename, item.name);
        // The button of a model that is slow or too large here doesn't invite.
        const good = () => !['slow', 'large'].includes((suit() || {}).level);
        li.parts.below.prepend(line);
        return (here, { may, toggle }) => {
            const p = store.progressOf(item.filename);
            // A model that was deleted since it arrived can be downloaded again.
            const is = here ? 'here' : p.is === 'done' ? 'none' : p.is;
            show(line, !here && is !== 'none');
            if (!line.hidden) line.draw(p);
            const room = hasRoom(size, store.state.freeBytes);
            setButtons(li.parts.buttons, `${is === 'here' || is === 'none' ? is : 'busy'}${may}${room}`, () => {
                if (is === 'here') return [el('span', 'model-is-here', '✓ On this computer'), button('Chat', 'btn-secondary', () => does.chat(item.filename)), toggle];
                if (is !== 'none') return [toggle];
                if (!may) return [el('span', 'model-off catalog-source-off', 'Set by your organisation'), toggle];
                const get = button(`Download ${sizeText(size)}`, `${room && good() ? 'btn-primary' : 'btn-secondary'} catalog-download`, () => store.download(item));
                get.setAttribute('aria-label', `Download ${item.name}, ${sizeText(size)}`);
                return [!room && el('span', 'model-off', 'Too little room on the drive'), get, toggle].filter(Boolean);
            });
        };
    }

    /** A model of our catalogue. */
    function entryRow(store, does, first) {
        const li = row('catalog-item');
        const { parts } = li;
        li.dataset.id = first.id;
        let e = first;
        const size = () => e.approx_size_bytes;
        const more = details(li, first.name, () => [
            table([['Version', version(e)], ['Memory', e.suit && e.suit.memory], ['Right now', e.message], ...madeBy(e), ['File', e.filename], ['Checked', check(e.sha256)]]),
            el('div', 'model-actions', ...sites()),
        ]);
        // The site the person prefers is behind "Download"; any other one is here.
        function sites() {
            if (here() || !may() || store.progressOf(e.filename).is !== 'none') return [];
            return e.sources.map((s) => button(`Download from ${label(s.id)}`, 'btn-secondary', () => store.download(ModelsStore.itemOf(e), s.id)));
        }
        const may = () => (store.state.mayDownload || !!e.atCoordinator) && e.allowed !== false;
        const here = () => !!e.downloaded || (store.state.models || []).some((m) => m.id === e.filename);
        const get = downloadPart(store, does, li, ModelsStore.itemOf(first), size(), () => e.suit);
        li.draw = (entry) => {
            e = entry;
            setText(parts.name, e.name);
            put(parts.tag, e.id === store.state.recommended ? 'Recommended for this computer' : '');
            li.classList.toggle('model-best', e.id === store.state.recommended);
            put(parts.about, e.about);
            facts(parts, e.suit, [e.maker]);
            get(here(), { may: may(), toggle: more.toggle });
            more.redraw(here(), may(), store.progressOf(e.filename).is === 'none', e.message, e.suit);
        };
        return li;
    }

    /** One version of a model found on Hugging Face. */
    function versionRow(store, does, repo, f, isBest) {
        const li = row('model-version');
        const { parts } = li;
        const item = ModelsStore.itemOfVersion(repo, f);
        const get = downloadPart(store, does, li, item, f.size_bytes, () => f.suit);
        setText(parts.name, f.quant || f.filename);
        put(parts.tag, isBest ? 'Best for this computer' : '');
        put(parts.about, capital(f.version));
        facts(parts, f.suit, [f.filename]);
        li.title = f.suit ? f.suit.memory : '';
        li.draw = () => get((store.state.models || []).some((m) => m.id === f.filename), { may: store.state.maySearch, toggle: null });
        return li;
    }

    /** A model found on Hugging Face: its versions are read when they are asked for. */
    function foundRow(store, does, m) {
        const li = row('model-found');
        const { parts } = li;
        const [publisher, name] = m.id.split('/');
        const list = el('ul', 'model-rows');
        const note = el('p', 'models-hint');
        const others = el('details', 'model-others', el('summary', ''), el('ul', 'model-rows'));
        const box = el('div', 'model-versions', note, list, others);
        let versions = null;
        show(box, false);
        parts.below.append(box);
        setText(parts.name, name.replace(/[-_]?GGUF$/i, ''));
        facts(parts, null, [`by ${publisher}`, `${Number(m.downloads).toLocaleString()} downloads`, m.licence ? `licence ${m.licence}` : 'licence not stated: check before use']);

        const toggle = button('Show versions', 'btn-secondary', async () => {
            const open = toggle.getAttribute('aria-expanded') !== 'true';
            toggle.setAttribute('aria-expanded', String(open));
            setText(toggle, open ? 'Hide versions' : 'Show versions');
            show(box, open);
            if (!open || versions) return;
            put(note, 'Reading the list of versions…');
            const r = await store.call('hfFiles', m.id);
            put(note, !r.success ? sentence(r.error || 'the list could not be read')
                : r.files.length ? '' : 'There is no version here that runs from a single file.');
            if (!r.success || !r.files.length) return;
            versions = { best: r.files.filter((f) => f.filename === r.best), others: r.files.filter((f) => f.filename !== r.best) };
            if (!versions.best.length) put(note, 'None of the versions runs on this computer.');
            li.draw();
        });
        toggle.setAttribute('aria-expanded', 'false');
        toggle.setAttribute('aria-label', `Versions of ${m.id}`);
        parts.buttons.append(toggle);
        show(others, false);

        li.draw = () => {
            if (!versions) return;
            const draw = (ul, files, best) => rows(ul, files, (f) => f.filename, (f) => versionRow(store, does, m.id, f, best));
            draw(list, versions.best, true);
            show(others, versions.others.length > 0);
            setText(others.firstElementChild, versions.best.length ? `Other versions (${versions.others.length})` : `All versions (${versions.others.length})`);
            draw(others.lastElementChild, versions.others, false);
        };
        return li;
    }

    // ─── The screen ──────────────────────────────────────────────────────────

    /**
     * The Models screen, with what the store knows; the caller has it asked
     * again (store.refresh()).
     *   does.chat(file)     opens the chat with this model, and starts it
     *   extra               more sections, for the Advanced view
     */
    function page(store, does, extra = []) {
        const room = el('p', 'models-room');
        const problem = el('p', 'models-problem');
        const again = button('Try again', 'btn-secondary', () => store.refresh());
        const trouble = el('div', 'card models-trouble', problem, again);
        const gpu = el('p', 'models-hint');

        const here = el('ul', 'model-rows');
        here.id = 'node-models-body';
        const none = el('p', 'models-none');

        const words = el('input');
        Object.assign(words, { type: 'search', maxLength: 100, id: 'model-search', placeholder: 'Search, for example: qwen, code, small' });
        words.setAttribute('aria-label', 'Search for a model');
        const go = el('button', 'btn btn-secondary', 'Search Hugging Face');
        go.type = 'submit';
        const form = el('form', 'models-search', words, go);
        const hint = el('p', 'models-hint');
        const rule = el('p', 'models-rule');
        rule.id = 'node-catalog-source-note';
        rule.setAttribute('role', 'status');

        const ours = el('ul', 'model-rows');
        ours.id = 'node-catalog-body';
        const nothing = el('p', 'models-none');
        const largeList = el('ul', 'model-rows');
        const large = el('details', 'model-others', el('summary', ''), largeList);

        const foundTitle = el('h4', 'models-found-title');
        const foundNote = el('p', 'models-none');
        foundNote.setAttribute('role', 'status');
        const foundList = el('ul', 'model-rows');
        const found = el('div', 'models-found', foundTitle, foundNote, foundList);
        found.id = 'model-search-results';
        let results = null; // { words, busy, error, list }

        const section = (title, ...inside) => {
            const h = el('h3', '', title);
            const s = el('section', 'models-section', h, ...inside);
            s.setAttribute('aria-label', title);
            return s;
        };
        const box = el('div', 'models',
            el('div', 'head', el('div', '', el('h2', '', 'Models'), el('p', '', 'A model is what answers you. Each works on this computer, also without the internet.')), room), trouble,
            section('On this computer', gpu, here, none),
            section('Get a model', form, hint, rule, ours, nothing, large, found), ...extra);

        words.addEventListener('input', () => { if (!typed()) results = null; draw(); });
        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            const asked = typed();
            if (!asked || !maySearch() || (results && results.busy)) return;
            results = { words: asked, busy: true, error: '', list: [] };
            draw();
            const r = await store.call('hfSearch', asked);
            if (!results || results.words !== asked) return; // cleared meanwhile
            results = { words: asked, busy: false, error: r.success ? '' : r.error || 'the search failed', list: r.success ? r.results : [] };
            draw();
        });
        const typed = () => words.value.trim();
        const maySearch = () => store.state.maySearch && store.state.searchEnabled;

        function draw() {
            const s = store.state;
            put(room, s.freeBytes >= 0 ? `${sizeText(s.freeBytes)} free on this computer` : '');
            put(problem, s.error ? `The models on this computer could not be read: ${sentence(s.error)}` : '');
            show(trouble, !!s.error);

            const models = s.models || [];
            put(gpu, models.length && s.gpuError ? `The graphics card could not be read (${s.gpuError}). Models can still be started.` : '');
            rows(here, models, (m) => m.id, (m) => modelRow(store, does, m));
            put(none, s.models && !models.length ? 'No model yet. Download one below: after that it answers without the internet.'
                : s.models || s.error ? '' : 'Looking for models…');

            // What is here already is in the list above, unless a person looks for it.
            const isHere = (e) => !!e.downloaded || models.some((m) => m.id === e.filename);
            const entries = inOrder(s.entries || [], s.recommended).filter((e) => (typed() ? matches(e, typed()) : !isHere(e)));
            const isLarge = (e) => !!e.suit && e.suit.level === 'large' && !isHere(e) && store.progressOf(e.filename).is === 'none';
            const make = (e) => entryRow(store, does, e);
            rows(ours, entries.filter((e) => !isLarge(e)), (e) => e.id, make);
            rows(largeList, entries.filter(isLarge), (e) => e.id, make);
            const tooLarge = entries.filter(isLarge).length;
            show(large, tooLarge > 0);
            setText(large.firstElementChild, `${tooLarge === 1 ? '1 model is' : `${tooLarge} models are`} too large for this computer`);

            const search = maySearch();
            show(form, s.mayDownload);
            show(go, search);
            go.disabled = !typed() || !!(results && results.busy);
            put(hint, !s.mayDownload ? '' : search ? 'Press Enter to search Hugging Face (United States) too. Only the words you type are sent there.'
                : s.maySearch ? 'Searching Hugging Face is switched off in Settings.' : '');
            put(rule, s.sourceText);
            put(nothing, s.catalogueError ? `The list could not be read: ${sentence(s.catalogueError)}`
                : !s.entries ? 'Loading…'
                    : entries.length ? ''
                        : typed() ? `None of the models we have tested matches “${typed()}”.${search ? ' Press Enter to search Hugging Face.' : ''}`
                            : 'All models we have tested are on this computer.');

            show(found, !!results);
            if (results) {
                setText(foundTitle, `On Hugging Face: “${results.words}”`);
                put(foundNote, results.busy ? 'Searching…' : results.error ? sentence(results.error) : results.list.length ? '' : 'Nothing was found.');
                rows(foundList, results.list, (m) => m.id, (m) => foundRow(store, does, m));
            }
        }

        const off = store.watch(() => { if (box.isConnected) draw(); else if (box.wasShown) off(); });
        setTimeout(() => { box.wasShown = true; }, 0);
        draw();
        return box;
    }

    // ─── The downloads ───────────────────────────────────────────────────────

    /** For the Downloads screen: what is running, waiting or has just arrived. */
    function bar(store, does) {
        const list = el('ul', 'bar-list');
        const said = el('p', 'bar-said'); // for screen readers: what has arrived
        said.setAttribute('role', 'status');
        const box = el('section', 'downloads-bar', list, said);
        box.setAttribute('aria-label', 'Downloads');

        function item({ filename, name }) {
            const line = track(store, filename, name);
            const ready = el('div', 'bar-ready');
            const li = el('li', 'bar-item', el('span', 'bar-name', name), line, ready);
            li.dataset.file = filename;
            li.draw = () => {
                const arrived = store.state.ready.includes(filename);
                show(line, !arrived);
                show(ready, arrived);
                if (!arrived) line.draw(store.progressOf(filename));
                else setButtons(ready, 'ready', () => [el('span', 'bar-text', '✓ On this computer'),
                    button('Chat', 'btn-primary', () => does.chat(filename)),
                    button('Close', 'btn-secondary', () => store.seen(filename))]);
            };
            return li;
        }

        function draw() {
            const open = store.open();
            show(box, open.length > 0);
            rows(list, open, (x) => x.filename, item);
            const names = open.filter((x) => store.state.ready.includes(x.filename)).map((x) => x.name);
            setText(said, names.length ? `Ready: ${names.join(', ')}` : '');
        }
        store.watch(draw);
        draw();
        return box;
    }

    const api = { sizeText, speedText, leftText, percent, progressText, sentence, modelBy, matches, inOrder, track, page, bar };
    root.ModelsView = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
