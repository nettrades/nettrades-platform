// =============================================================================
// FILE: launcher/models-store.js
// PURPOSE:
//   The models of this computer, and their downloads, as the page knows them.
//   One store serves the Models screen, the bar at the bottom of the window
//   (models-view.js) and the first-run welcome (page/welcome.js), so all three show
//   the same thing, and a download goes on when the person opens another
//   screen.
//
//     store.state       what is known, see below
//     store.watch(f)    calls f after every change; returns a function that
//                       ends it
//     store.refresh()   asks the NODE for everything again
//     store.download(item, site) / pause / resume / cancel(job)
//     store.start(file) / stop() / remove(file)
//     store.progressOf(file)   how far one model is, for its row
//     store.open()      the downloads the bar shows
//
//   While something downloads, the store asks the NODE every second how far
//   it is. A download that ends well refreshes the lists. One that fails
//   goes to DownloadSites.afterFailure: the other site is tried by itself
//   when the person has switched that on, and offered otherwise. It is the
//   same file with the same SHA-256 there, and the NODE goes on from what
//   has arrived.
//
//   A file name names a model on the NODE, so everything here goes by it.
//
//   index.html loads this as a plain script (ModelsStore), the tests with
//   require. It has no screen of its own.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    const DownloadSites = root.DownloadSites || require('./download-sites');
    const ModelSource = root.ModelSource || require('./model-source');
    const POLL_MS = 1000;

    /**
     *   api     window.api
     *   prefs   () => a promise of the person's download sites (DownloadSites.normalisePrefs)
     *   say     (text, type) => tells the person something in passing
     *   later   setTimeout; the tests have their own
     */
    function createStore({ api, prefs, say = () => {}, later = (f, ms) => setTimeout(f, ms) }) {
        const state = {
            models: null,       // the models on this computer; null until they are known
            loaded: '',         // the file of the model that is loaded
            starting: '',       // the file of the model that is being started
            error: '',          // why the models could not be read
            gpuError: '',       // why the graphics cards could not be read
            entries: null,      // our catalogue; null until it is known
            recommended: null,  // the id of the entry that suits this computer best
            catalogueError: '',
            mayDownload: true,  // the organisation's rules for our catalogue ...
            maySearch: true,    // ... and for everything else
            searchEnabled: true, // the person's own switch in Settings
            sourceText: '',     // the organisation's rules, in words
            dockerOnly: [],
            downloads: [],      // the NODE's downloads, the oldest first
            freeBytes: -1,      // on the drive with the models; -1: not known
            downloadsError: '', // why the downloads could not be read
            ready: [],          // files that arrived while the page was open
        };
        const watchers = new Set();
        // What the page knows about a download that the NODE doesn't: where
        // else the file is, and which sites were tried. By file name:
        // { item, tried, starting, error, next }.
        const attempts = new Map();

        const changed = () => { for (const f of [...watchers]) f(state); };
        const label = (site) => DownloadSites.siteLabel(site);

        async function call(name, ...args) {
            try { return (await api[name](...args)) || { success: false, error: 'no answer' }; } catch (e) { return { success: false, error: e.message || String(e) }; }
        }

        // ─── What there is ───────────────────────────────────────────────────

        async function refreshModels() {
            const r = await call('nodeModelAdmission');
            state.error = r.success ? '' : r.error || 'unknown error';
            if (r.success) {
                state.models = Array.isArray(r.models) ? r.models : [];
                state.loaded = r.loaded || '';
                state.gpuError = r.gpuError || '';
            }
            changed();
        }

        async function refreshCatalogue() {
            const r = await call('nodeCatalog');
            state.catalogueError = r.success ? '' : r.error || 'unknown error';
            if (r.success) {
                const allows = (want) => r.modelSource === undefined || ModelSource.allows(r.modelSource, want);
                state.entries = Array.isArray(r.entries) ? r.entries : [];
                state.recommended = r.recommended || null;
                state.mayDownload = allows('catalogue');
                state.maySearch = allows('internet');
                state.searchEnabled = r.searchEnabled !== false;
                state.sourceText = [r.ownModelsText, !state.maySearch && r.modelSourceText, r.coordinatorError].filter(Boolean).join(' ');
                state.dockerOnly = r.dockerOnly || [];
            }
            changed();
        }

        let asking = null; // one question at a time
        let timer = null;
        async function refreshDownloads() {
            const first = !asking;
            if (first) asking = askDownloads().finally(() => { asking = null; });
            const ended = await asking;
            if (first) await follow(ended);
        }

        /** Asks the NODE how far each download is: a promise of those that have ended since. */
        async function askDownloads() {
            const r = await call('nodeDownloads');
            const before = new Map(state.downloads.map((j) => [j.id, j.state]));
            state.downloadsError = r.success ? '' : r.error || 'unknown error';
            if (r.success) {
                state.downloads = Array.isArray(r.downloads) ? r.downloads : [];
                state.freeBytes = Number.isFinite(r.freeBytes) ? r.freeBytes : -1;
            }
            changed();
            // While the NODE doesn't answer, what was running still counts as
            // running: the next answer says what became of it.
            if (state.downloads.some((j) => j.state === 'running') && !timer) {
                timer = later(() => { timer = null; refreshDownloads(); }, POLL_MS);
            }
            return state.downloads.filter((j) => (j.state === 'done' || j.state === 'failed') && before.has(j.id) && before.get(j.id) !== j.state);
        }

        async function follow(ended) {
            const done = ended.filter((j) => j.state === 'done').map((j) => j.filename);
            for (const f of done) attempts.delete(f);
            if (done.length) {
                // A file for pictures (#933) is nothing to chat with: its model says now that it can see.
                const arrived = done.filter((f) => !isPart(f));
                state.ready = [...state.ready.filter((f) => !done.includes(f)), ...arrived];
                await Promise.all([refreshModels(), refreshCatalogue()]);
            }
            for (const j of ended.filter((x) => x.state === 'failed')) await failed(j.filename, j.error || 'unknown error');
            if (ended.length) changed();
        }

        const refresh = () => Promise.all([refreshModels(), refreshCatalogue(), refreshDownloads()]);

        // ─── Downloads ───────────────────────────────────────────────────────

        /**
         * Downloads a model.
         *   item   { filename, name, entry, repo, sites }: entry is its id in
         *          our catalogue; a model found by the search has a repo instead
         *   site   where from; without one, the Coordinator when it has the
         *          model, or the site the person prefers
         */
        async function download(item, site) {
            const old = attempts.get(item.filename);
            if (old && old.starting) return;
            // After a failure, another site belongs to the same attempt.
            const tried = old && old.error && site && !old.tried.includes(site) ? old.tried : [];
            const a = { item, tried, starting: true, error: '', next: null };
            attempts.set(item.filename, a);
            changed();
            const { COORDINATOR } = DownloadSites;
            await from(a, site || (item.sites.includes(COORDINATOR) ? COORDINATOR : (await prefs()).preferred));
        }

        async function from(a, site) {
            const { item } = a;
            Object.assign(a, { tried: [...a.tried, site], starting: true, error: '', next: null });
            changed();
            const r = item.entry ? await call('nodeCatalogDownload', item.entry, site) : await call('hfDownload', item.repo, item.filename, site);
            a.starting = false;
            if (r.success && r.data) {
                // Known at once, so that its end isn't missed when it is a short one.
                state.downloads = [...state.downloads.filter((j) => j.filename !== item.filename),
                    { ...r.data, name: item.name, site, entry: item.entry || null, state: 'running' }];
                state.ready = state.ready.filter((f) => f !== item.filename);
                changed();
                // Not the answer to a question asked before it began.
                await asking;
                return refreshDownloads();
            }
            if (r.cancelled) attempts.delete(item.filename);
            // Switched off, by the person or the organisation: no site changes that.
            else if (r.off || r.setByOrganisation) a.error = r.error;
            else await failed(item.filename, r.error || 'unknown error');
            changed();
        }

        async function failed(filename, error) {
            const a = attempts.get(filename);
            if (!a) return; // begun before the page was open: its row shows the NODE's reason
            a.error = error;
            const plan = DownloadSites.afterFailure({ sources: a.item.sites.map((id) => ({ id })), tried: a.tried, prefs: await prefs() });
            if (plan.action === 'auto') {
                say(`Trying ${label(plan.source.id)}: the same file, with the same SHA-256`, 'info');
                await from(a, plan.source.id);
                return;
            }
            a.next = plan.source ? plan.source.id : null;
        }

        async function change(name, job, what) {
            const r = await call(name, job.id);
            if (!r.success) say(`❌ Not ${what}: ${r.error || 'unknown error'}`, 'error');
            await asking;
            await refreshDownloads();
            return !!r.success;
        }

        const pause = (job) => change('nodeDownloadPause', job, 'paused');

        async function resume(job) {
            // Known from here on, so that a failure can go on from the other site.
            const entry = (state.entries || []).find((e) => e.id === job.entry);
            if (entry && !attempts.has(job.filename)) attempts.set(job.filename, { item: itemOf(entry), tried: job.site ? [job.site] : [], starting: false, error: '', next: null });
            const a = attempts.get(job.filename);
            if (a) Object.assign(a, { error: '', next: null });
            return change('nodeDownloadResume', job, 'continued');
        }

        /** Ends a download; what has arrived is deleted. A model that is complete stays. */
        async function cancel(job) {
            attempts.delete(job.filename);
            state.ready = state.ready.filter((f) => f !== job.filename);
            return change('nodeDownloadRemove', job, 'cancelled');
        }

        /** Takes a model that arrived, or an attempt that failed, off the bar. */
        function seen(filename) {
            attempts.delete(filename);
            state.ready = state.ready.filter((f) => f !== filename);
            const done = state.downloads.find((j) => j.filename === filename && j.state === 'done');
            if (done) return cancel(done);
            changed();
            return Promise.resolve(true);
        }

        /**
         * How far a model is, for its row:
         *   { is, job, error, next }
         *   is      none, starting, running, paused, failed or done
         *   error   why it failed
         *   next    the site it can be tried from after a failure
         */
        function progressOf(filename) {
            const a = attempts.get(filename);
            const job = state.downloads.find((j) => j.filename === filename) || null;
            if (a && a.starting) return { is: 'starting', job, error: '', next: null };
            if (a && a.error && !(job && job.state === 'running')) return { is: 'failed', job, error: a.error, next: a.next };
            if (!job) return { is: 'none', job: null, error: '', next: null };
            if (job.state === 'failed') {
                const entry = (state.entries || []).find((e) => e.id === job.entry);
                const other = entry && entry.sources.find((s) => s.id !== job.site);
                return { is: 'failed', job, error: job.error || 'unknown error', next: other ? other.id : null };
            }
            return { is: job.state, job, error: '', next: null };
        }

        /** What the bar at the bottom of the window shows: [{ filename, name }], the oldest first. */
        function open() {
            const found = new Map();
            for (const j of state.downloads) if (j.state !== 'done' || state.ready.includes(j.filename)) found.set(j.filename, j.name);
            for (const [f, a] of attempts) if (a.starting || a.error) found.set(f, a.item.name);
            return [...found].map(([filename, name]) => ({ filename, name: name || filename }));
        }

        /** Tries a failed download again from another site. */
        function tryFrom(filename, site) {
            const a = attempts.get(filename);
            const entry = (state.entries || []).find((e) => e.filename === filename);
            const item = a ? a.item : entry && itemOf(entry);
            return item ? download(item, site) : Promise.resolve();
        }

        // ─── The models here ─────────────────────────────────────────────────

        /** Starts a model: a promise of { success, error }. */
        async function start(file) {
            state.starting = file;
            changed();
            const r = await call('nodeLoadModel', file);
            if (state.starting === file) state.starting = '';
            await refreshModels();
            return { success: !!r.success, error: r.success ? '' : r.error || 'unknown error' };
        }

        async function stop() {
            const r = await call('nodeUnloadModel');
            if (!r.success) say(`❌ Not stopped: ${r.error || 'unknown error'}`, 'error');
            await refreshModels();
            return !!r.success;
        }

        /** Deletes a model from this computer: a promise of { success, error }. */
        async function remove(file) {
            const r = await call('nodeModelDelete', file);
            if (r.success) state.ready = state.ready.filter((f) => f !== file);
            await refresh();
            return { success: !!r.success, error: r.success ? '' : r.error || 'unknown error' };
        }

        return {
            state, refresh, refreshModels, refreshCatalogue, refreshDownloads,
            download, tryFrom, pause, resume, cancel, seen, progressOf, open, start, stop, remove, call,
            watch(f) { watchers.add(f); return () => watchers.delete(f); },
        };
    }

    /** A model's second file, with which it looks at pictures (engine.PicturePart in the NODE). */
    const isPart = (filename) => /^mmproj-/i.test(filename);

    /** An entry of our catalogue as download() takes it. */
    const itemOf = (entry) => ({ filename: entry.filename, name: entry.name, entry: entry.id, repo: null, sites: entry.sources.map((s) => s.id) });

    /** A version found by the search on Hugging Face as download() takes it. */
    const itemOfVersion = (repo, file) => ({ filename: file.filename, name: file.name, entry: null, repo, sites: Object.keys(DownloadSites.SITES) });

    const api = { createStore, itemOf, itemOfVersion, isPart };
    root.ModelsStore = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
