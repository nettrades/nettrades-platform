'use strict';
// The models of this computer and their downloads, as the page knows them
// (models-store.js): what the Models screen, the bar at the bottom of the
// window and the welcome show.
const test = require('node:test');
const assert = require('node:assert');
const { createStore, itemOf, itemOfVersion } = require('../models-store');

const HF = 'huggingface';
const MS = 'modelscope';
const ENTRY = { id: 'small-2b', name: 'Small 2B', filename: 'Small-2B-Q4_K_M.gguf', sources: [{ id: HF, label: 'Hugging Face' }, { id: MS, label: 'ModelScope' }] };
const ID = '0123456789abcdef';
const settle = () => new Promise((r) => setTimeout(r, 0));

/**
 * A store with a NODE that has one download at most. node.job is what it
 * says about it. The store's clock stands still until tick().
 */
function setup({ autoFallback = false, answers = {}, catalogue = {} } = {}) {
    const calls = [];
    const node = { job: null, models: [], loaded: '' };
    const start = (site, filename, name) => {
        node.job = { id: ID, filename, name, site, entry: filename === ENTRY.filename ? ENTRY.id : null, state: 'running', phase: 'connecting', downloaded_bytes: 0, total_bytes: 100 };
        return { success: true, data: { id: ID, filename, state: 'running', downloaded_bytes: 0, total_bytes: 100 } };
    };
    const api = {
        nodeDownloads: () => ({ success: true, downloads: node.job ? [{ ...node.job }] : [], freeBytes: 1000 }),
        nodeModelAdmission: () => ({ success: true, models: node.models, loaded: node.loaded }),
        nodeCatalog: () => ({ success: true, modelSource: 'internet', recommended: ENTRY.id, entries: [ENTRY], ...catalogue }),
        nodeCatalogDownload: (id, site) => start(site, ENTRY.filename, ENTRY.name),
        hfDownload: (repo, filename, site) => start(site, filename, 'Found 3B'),
        nodeDownloadPause: () => { node.job.state = 'paused'; return { success: true }; },
        nodeDownloadResume: () => { node.job.state = 'running'; return { success: true }; },
        nodeDownloadRemove: () => { node.job = null; return { success: true }; },
        nodeModelDelete: (file) => { node.models = node.models.filter((m) => m.id !== file); return { success: true }; },
        nodeLoadModel: (file) => { node.loaded = file; return { success: true }; },
        nodeUnloadModel: () => { node.loaded = ''; return { success: true }; },
        ...answers,
    };
    const recorded = Object.fromEntries(Object.entries(api).map(([name, f]) => [name, async (...args) => { calls.push([name, ...args]); return f(...args); }]));
    const said = [];
    const waiting = [];
    const store = createStore({ api: recorded, prefs: async () => ({ preferred: HF, autoFallback }), say: (text) => said.push(text), later: (f, ms) => { assert.strictEqual(ms, 1000); waiting.push(f); } });
    // A second passes: what waited runs, and what follows from it.
    const tick = async () => { for (const f of waiting.splice(0)) f(); for (let i = 0; i < 20; i++) await settle(); };
    const asked = (name) => calls.filter(([n]) => n === name).map(([, ...args]) => args);
    return { store, node, said, waiting, tick, asked };
}

test('a download shows how far it is each second, and the model when it has arrived', async () => {
    const { store, node, waiting, tick, asked } = setup();
    const seen = [];
    const off = store.watch(() => seen.push(store.progressOf(ENTRY.filename).is));
    await store.refresh();
    assert.strictEqual(waiting.length, 0, 'nothing to ask for while nothing downloads');

    await store.download(itemOf(ENTRY));
    assert.deepStrictEqual(asked('nodeCatalogDownload'), [[ENTRY.id, HF]]); // the site the person prefers
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'running');
    node.job.downloaded_bytes = 40;
    await tick();
    assert.strictEqual(store.progressOf(ENTRY.filename).job.downloaded_bytes, 40);
    assert.strictEqual(waiting.length, 1, 'one question a second');

    node.job.state = 'done';
    node.models = [{ id: ENTRY.filename }];
    await tick();
    assert.deepStrictEqual(store.state.ready, [ENTRY.filename]);
    assert.deepStrictEqual(store.state.models, [{ id: ENTRY.filename }], 'the list has the new model');
    assert.strictEqual(waiting.length, 0);
    assert.ok(seen.includes('starting') && seen.includes('running') && seen.includes('done'), seen.join());

    const before = seen.length;
    off();
    await store.refresh();
    assert.strictEqual(seen.length, before);
});

test('a model that was here already is not announced again', async () => {
    const { store, node } = setup();
    node.job = { id: ID, filename: 'old.gguf', state: 'done' };
    await store.refresh();
    await store.refresh();
    assert.deepStrictEqual(store.state.ready, []);
});

test('pause, continue and cancel', async () => {
    const { store, node, waiting, tick, asked } = setup();
    await store.refresh();
    await store.download(itemOf(ENTRY));
    await store.pause(store.progressOf(ENTRY.filename).job);
    await tick();
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'paused');
    assert.strictEqual(waiting.length, 0, 'a paused download is not asked about');
    await store.resume(store.progressOf(ENTRY.filename).job);
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'running');
    assert.strictEqual(waiting.length, 1);
    await store.cancel(store.progressOf(ENTRY.filename).job);
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'none');
    assert.strictEqual(node.job, null);
    assert.deepStrictEqual([asked('nodeDownloadPause'), asked('nodeDownloadResume'), asked('nodeDownloadRemove')], [[[ID]], [[ID]], [[ID]]]);
});

test('what cannot be done is said, and the download is shown as it is', async () => {
    const { store, said } = setup({ answers: { nodeDownloadPause: () => ({ success: false, error: 'the file has no checksum' }) } });
    await store.download(itemOf(ENTRY));
    assert.strictEqual(await store.pause(store.progressOf(ENTRY.filename).job), false);
    assert.deepStrictEqual(said, ['❌ Not paused: the file has no checksum']);
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'running');
});

test('a download that fails offers the other site, and asks it for nothing by itself', async () => {
    const { store, node, tick, asked } = setup();
    await store.refresh();
    await store.download(itemOf(ENTRY));
    Object.assign(node.job, { state: 'failed', error: 'the site answered 503' });
    await tick();
    const p = store.progressOf(ENTRY.filename);
    assert.deepStrictEqual([p.is, p.error, p.next], ['failed', 'the site answered 503', MS]);
    assert.deepStrictEqual(asked('nodeCatalogDownload'), [[ENTRY.id, HF]]);

    await store.tryFrom(ENTRY.filename, MS);
    assert.deepStrictEqual(asked('nodeCatalogDownload'), [[ENTRY.id, HF], [ENTRY.id, MS]]);
    Object.assign(node.job, { state: 'failed', error: 'no connection' });
    await tick();
    assert.strictEqual(store.progressOf(ENTRY.filename).next, null, 'both sites were tried');
});

test('with the automatic retry on, the other site is tried once', async () => {
    const { store, node, said, tick, asked } = setup({ autoFallback: true });
    await store.refresh();
    await store.download(itemOf(ENTRY));
    Object.assign(node.job, { state: 'failed', error: 'the site answered 503' });
    await tick();
    assert.deepStrictEqual(asked('nodeCatalogDownload'), [[ENTRY.id, HF], [ENTRY.id, MS]]);
    assert.deepStrictEqual(said, ['Trying ModelScope (China): the same file, with the same SHA-256']);
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'running');
    Object.assign(node.job, { state: 'failed', error: 'no connection' });
    await tick();
    const p = store.progressOf(ENTRY.filename);
    assert.deepStrictEqual([p.is, p.error, p.next], ['failed', 'no connection', null]);
    assert.strictEqual(asked('nodeCatalogDownload').length, 2);
});

test('a download that does not start fails in the same way', async () => {
    let site = null;
    const { store, asked } = setup({ autoFallback: true, answers: { nodeCatalogDownload: (id, from) => { site = from; return { success: false, error: `${from} is down` }; } } });
    await store.download(itemOf(ENTRY));
    assert.deepStrictEqual(asked('nodeCatalogDownload'), [[ENTRY.id, HF], [ENTRY.id, MS]]);
    assert.strictEqual(site, MS);
    const p = store.progressOf(ENTRY.filename);
    assert.deepStrictEqual([p.is, p.job, p.error, p.next], ['failed', null, 'modelscope is down', null]);
    await store.seen(ENTRY.filename);
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'none');
});

test('what the organisation switched off is not tried from another site', async () => {
    for (const refused of [{ setByOrganisation: true, error: 'Your organisation allows only models from the NETTRADES catalogue on this computer.' }, { off: true, error: 'Model search is turned off in Settings.' }]) {
        const { store, asked } = setup({ autoFallback: true, answers: { hfDownload: () => ({ success: false, ...refused }) } });
        await store.download(itemOfVersion('a/b', { filename: 'Found-3B-Q4_K_M.gguf', name: 'Found 3B' }));
        const p = store.progressOf('Found-3B-Q4_K_M.gguf');
        assert.deepStrictEqual([p.is, p.error, p.next], ['failed', refused.error, null]);
        assert.deepStrictEqual(asked('hfDownload'), [['a/b', 'Found-3B-Q4_K_M.gguf', HF]]);
    }
});

test('the person can say no to a download', async () => {
    const { store } = setup({ answers: { nodeCatalogDownload: () => ({ success: false, cancelled: true, error: 'Download cancelled' }) } });
    await store.download(itemOf(ENTRY));
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'none');
});

test('a download from before the page was open can be continued, and goes on from the other site', async () => {
    const { store, node, tick } = setup();
    node.job = { id: ID, filename: ENTRY.filename, name: ENTRY.name, entry: ENTRY.id, site: HF, state: 'paused', downloaded_bytes: 40, total_bytes: 100 };
    await store.refresh();
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'paused');
    await store.resume(store.progressOf(ENTRY.filename).job);
    Object.assign(node.job, { state: 'failed', error: 'no connection' });
    await tick();
    assert.strictEqual(store.progressOf(ENTRY.filename).next, MS);
    // One that had failed before the page was open: the catalogue says where else it is.
    const later = setup();
    later.node.job = { ...node.job };
    await later.store.refresh();
    const p = later.store.progressOf(ENTRY.filename);
    assert.deepStrictEqual([p.is, p.error, p.next], ['failed', 'no connection', MS]);
    // For a model found by the search, nobody knows any more: it can be continued.
    later.node.job = { ...node.job, filename: 'Found-3B-Q4_K_M.gguf', entry: null };
    await later.store.refresh();
    assert.strictEqual(later.store.progressOf('Found-3B-Q4_K_M.gguf').next, null);
});

test('while the NODE does not answer, a download stays as it was, and is asked about again', async () => {
    let away = false;
    const job = { id: ID, filename: ENTRY.filename, name: ENTRY.name, entry: ENTRY.id, site: HF, state: 'running', phase: 'downloading', downloaded_bytes: 40, total_bytes: 100 };
    const { store, waiting, tick } = setup({ answers: {
        nodeDownloads: () => (away ? { success: false, error: 'no connection' } : { success: true, downloads: [{ ...job }], freeBytes: -1 }) } });
    await store.refresh();
    away = true;
    await tick();
    assert.strictEqual(store.state.downloadsError, 'no connection');
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'running');
    assert.strictEqual(waiting.length, 1, 'it is asked again');
    away = false;
    job.state = 'paused'; // the NODE started again
    await tick();
    assert.strictEqual(store.state.downloadsError, '');
    assert.strictEqual(store.progressOf(ENTRY.filename).is, 'paused');
    assert.strictEqual(waiting.length, 0);
});

test('start, stop and delete a model', async () => {
    const { store, node, asked } = setup();
    node.models = [{ id: 'a.gguf' }, { id: 'b.gguf' }];
    await store.refresh();
    const starting = store.start('a.gguf');
    assert.strictEqual(store.state.starting, 'a.gguf');
    assert.deepStrictEqual(await starting, { success: true, error: '' });
    assert.deepStrictEqual([store.state.starting, store.state.loaded], ['', 'a.gguf']);
    await store.stop();
    assert.strictEqual(store.state.loaded, '');
    assert.deepStrictEqual(await store.remove('a.gguf'), { success: true, error: '' });
    assert.deepStrictEqual(store.state.models, [{ id: 'b.gguf' }]);
    assert.deepStrictEqual(asked('nodeModelDelete'), [['a.gguf']]);
});

test('a model that cannot start or be deleted says why', async () => {
    const { store } = setup({ answers: {
        nodeLoadModel: () => ({ success: false, status: 409, error: 'This model needs ~15 GB; only 2 GB free.' }),
        nodeModelDelete: () => { throw new Error('the NODE is gone'); } } });
    assert.deepStrictEqual(await store.start('a.gguf'), { success: false, error: 'This model needs ~15 GB; only 2 GB free.' });
    assert.strictEqual(store.state.starting, '');
    assert.deepStrictEqual(await store.remove('a.gguf'), { success: false, error: 'the NODE is gone' });
});

test('the rules of the organisation for models', async () => {
    const rules = async (modelSource, more) => {
        const { store } = setup({ catalogue: { modelSource, modelSourceText: `rule: ${modelSource}`, ...more } });
        await store.refresh();
        const { mayDownload, maySearch, searchEnabled, sourceText } = store.state;
        return [mayDownload, maySearch, searchEnabled, sourceText];
    };
    assert.deepStrictEqual(await rules('internet'), [true, true, true, '']);
    assert.deepStrictEqual(await rules('catalogue'), [true, false, true, 'rule: catalogue']);
    assert.deepStrictEqual(await rules('cache'), [false, false, true, 'rule: cache']);
    assert.deepStrictEqual(await rules('something new'), [false, false, true, 'rule: something new']);
    assert.deepStrictEqual(await rules('internet', { searchEnabled: false }), [true, true, false, '']);
    // The NODE didn't say: its own answer to a download decides.
    assert.deepStrictEqual(await rules(undefined), [true, true, true, '']);
});

test('lists that cannot be read keep what was known, with the reason', async () => {
    let away = false;
    const { store, node } = setup({ answers: {
        nodeModelAdmission: () => (away ? { success: false, error: 'the NODE did not start' } : { success: true, models: [{ id: 'a.gguf' }], loaded: 'a.gguf' }),
        nodeCatalog: () => (away ? { success: false, error: 'the NODE did not start' } : { success: true, entries: [ENTRY] }) } });
    node.models = [];
    await store.refresh();
    away = true;
    await store.refresh();
    assert.deepStrictEqual([store.state.error, store.state.catalogueError], ['the NODE did not start', 'the NODE did not start']);
    assert.strictEqual(store.state.models.length, 1);
    assert.strictEqual(store.state.entries.length, 1);
});

test('a model that the Coordinator has comes from there first, then from a site', async () => {
    const entry = { ...ENTRY, atCoordinator: true, sources: [{ id: 'coordinator' }, ...ENTRY.sources] };
    const { store, node, tick, asked } = setup({ catalogue: { entries: [entry], modelSource: 'cache', coordinatorError: 'Not all can be shown.' } });
    await store.refresh();
    assert.match(store.state.sourceText, /Not all can be shown\.$/);
    await store.download(itemOf(entry));
    assert.deepStrictEqual(asked('nodeCatalogDownload'), [[ENTRY.id, 'coordinator']]);
    Object.assign(node.job, { state: 'failed', error: 'the Coordinator went away' });
    await tick();
    assert.strictEqual(store.progressOf(ENTRY.filename).next, HF, 'offered, not done by itself');
});
