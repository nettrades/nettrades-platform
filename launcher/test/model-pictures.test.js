'use strict';
// A model's second file, with which it looks at pictures (#933): in the
// catalogue, as a download, and never as a model.
const test = require('node:test');
const assert = require('node:assert');
const cat = require('../model-catalog');
const hf = require('../hf-search');
const { createStore, isPart } = require('../models-store');

test('most models of the catalogue have one, pinned like the model itself', () => {
    const seeing = cat.CATALOG.filter((e) => e.pictures);
    assert.strictEqual(seeing.length, 9);
    for (const e of seeing) {
        const p = e.pictures;
        assert.match(p.sha256, /^[0-9a-f]{64}$/, e.id);
        assert.ok(p.approx_size_bytes > 1e8 && p.approx_size_bytes < e.approx_size_bytes, e.id);
        assert.strictEqual(p.filename, `mmproj-${e.filename}`, 'where the NODE looks for it (engine.PicturePart)');
        // The same place as the model, and the publisher's own name of it.
        assert.deepStrictEqual(p.sources.map((s) => s.url), e.sources.map((s) => s.url.replace(/[^/]+$/, p.file)));
        assert.ok(hf.isPicturePart(p.file), p.file);
    }
});

test('it is found to be downloaded, and is never offered as a model', () => {
    const e = cat.byId('qwen3.5-4b-q4_k_m');
    assert.strictEqual(cat.byId('qwen3.5-4b-q4_k_m:pictures'), e.pictures);
    assert.strictEqual(cat.sourceOf(e.pictures.id, 'modelscope'), e.pictures.sources[1]);
    assert.strictEqual(cat.byFile(e.pictures.filename, e.pictures.sha256), e.pictures);
    assert.strictEqual(cat.nameOf(e.pictures.filename), 'Qwen3.5 4B, for pictures');
    assert.ok(cat.CATALOG.every((m) => !isPart(m.filename)));
    assert.ok(!hf.isOfferedFile('mmproj-F16.gguf') && !hf.isPicturePart('model.gguf') && !hf.isPicturePart('../mmproj.gguf'));
});

test('when it has arrived, the models are read again and nobody is asked to chat with it', async () => {
    const answers = [{ state: 'running' }, { state: 'done' }];
    const asked = [];
    const api = new Proxy({}, { get: (_, name) => async () => {
        asked.push(name);
        if (name === 'nodeDownloads') return { success: true, downloads: [{ id: '1', filename: 'mmproj-a.gguf', name: 'A, for pictures', ...answers[0] }] };
        return { success: true, models: [], entries: [] };
    } });
    const later = [];
    const store = createStore({ api, say: () => {}, prefs: async () => ({ preferred: 'huggingface' }), later: (f) => later.push(f) });
    await store.refresh();
    assert.strictEqual(store.open().length, 1, 'while it is on its way it is shown');
    answers.shift();
    asked.length = 0;
    later.pop()();
    await new Promise((r) => { setTimeout(r, 20); });
    assert.ok(asked.includes('nodeModelAdmission'), asked.join());
    assert.deepStrictEqual([store.state.ready, store.open()], [[], []]);
});
