'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const cat = require('../model-catalog');
const va = require('../vram-admission');

// Same rule as nettrades-netsvc/internal/engine modelNameRE.
const DAEMON_NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.[gG][gG][uU][fF]$/;

test('catalogue entries are complete and acceptable to the daemon', () => {
    const ids = new Set();
    for (const e of cat.CATALOG) {
        assert.ok(!ids.has(e.id), 'duplicate id ' + e.id); ids.add(e.id);
        assert.match(e.filename, DAEMON_NAME_RE, e.id);
        assert.ok(Array.isArray(e.sources) && e.sources.length >= 1, e.id + ': at least one source');
        const srcIds = new Set();
        for (const src of e.sources) {
            assert.ok(!srcIds.has(src.id), e.id + ': duplicate source ' + src.id); srcIds.add(src.id);
            assert.ok(src.label, e.id + '/' + src.id + ': label');
            const u = new URL(src.url);
            assert.strictEqual(u.protocol, 'https:', `${e.id}/${src.id}: the daemon only downloads over https`);
            assert.strictEqual(u.username + u.password, '', `${e.id}/${src.id}: no credentials in the URL`);
            assert.ok(u.pathname.endsWith('/' + e.filename), `${e.id}/${src.id}: URL ends with the catalogue file name`);
        }
        assert.ok(e.sha256 === null || /^[0-9a-f]{64}$/.test(e.sha256), e.id + ': sha256 is null or 64 lowercase hex');
        assert.ok(Number.isInteger(e.approx_size_bytes) && e.approx_size_bytes > 0, e.id);
        assert.ok(Object.isFrozen(e), e.id + ' frozen');
    }
    assert.ok(cat.CATALOG.length >= 2);
    assert.strictEqual(cat.byId(cat.CATALOG[0].id), cat.CATALOG[0]);
    assert.strictEqual(cat.byId('../../etc/passwd'), null);
    assert.strictEqual(cat.byId(undefined), null);
});

test('both sources are offered, and the pinned models carry the Hugging Face LFS digest and size', () => {
    for (const e of cat.CATALOG) {
        assert.deepStrictEqual(e.sources.map((x) => x.id).sort(), ['huggingface', 'modelscope'], e.id);
        assert.match(e.sources.find((x) => x.id === 'huggingface').url, /^https:\/\/huggingface\.co\/unsloth\//, e.id);
        assert.match(e.sources.find((x) => x.id === 'modelscope').url, /^https:\/\/www\.modelscope\.cn\/models\/unsloth\//, e.id);
    }
    const small = cat.byId('deepseek-r1-distill-qwen-1.5b-q4_k_m');
    assert.strictEqual(small.sha256, 'f3bdf9cf31dee4b57ae4e455a1cb0d01b5c2c1b50d72d3112141c195506c2840');
    assert.strictEqual(small.approx_size_bytes, 1117321312);
    const seven = cat.byId('deepseek-r1-distill-qwen-7b-q4_k_m');
    assert.strictEqual(seven.sha256, '78272d8d32084548bd450394a560eb2d70de8232ab96a725769b1f9171235c1c');
    assert.strictEqual(seven.approx_size_bytes, 4683073248);
});

test('sourceOf only resolves a known source of a known model', () => {
    const id = cat.CATALOG[0].id;
    assert.strictEqual(cat.sourceOf(id, 'huggingface').id, 'huggingface');
    assert.strictEqual(cat.sourceOf(id, 'modelscope').id, 'modelscope');
    for (const bad of ['https://evil.example/x.gguf', 'HuggingFace', '', undefined, null, { id: 'huggingface' }]) {
        assert.strictEqual(cat.sourceOf(id, bad), null, String(bad));
    }
    assert.strictEqual(cat.sourceOf('nope', 'huggingface'), null);
});

test('every Docker name is one scripts/download-model.sh accepts (the Download buttons once sent names it rejected)', () => {
    const script = fs.readFileSync(path.join(__dirname, '..', '..', 'scripts', 'download-model.sh'), 'utf8');
    const from = script.indexOf('case "$MODEL_NAME" in');
    assert.ok(from >= 0, 'model case block not found');
    const caseBlock = script.slice(from, script.indexOf('\nesac', from));
    const accepted = new Set();
    for (const m of caseBlock.matchAll(/^\s{4}([a-z0-9.|-]+)\)\s*$/gm)) m[1].split('|').forEach((n) => accepted.add(n));
    assert.ok(accepted.has('deepseek-1.5b') && accepted.has('deepseek-7b'), [...accepted].join(','));
    for (const e of [...cat.CATALOG, ...cat.DOCKER_ONLY]) {
        assert.ok(accepted.has(e.docker.model), `${e.id}: docker model "${e.docker.model}" is not in download-model.sh (${[...accepted].join(', ')})`);
        assert.match(e.docker.format, /^(gguf|hf)$/, e.id);
    }
});

test('the renderer can only ask for a catalogue id, never a URL', () => {
    const pre = fs.readFileSync(path.join(__dirname, '..', 'preload.js'), 'utf8');
    assert.match(pre, /nodeCatalogDownload: \(id, sourceId\) => ipcRenderer\.invoke\('node-catalog-download', id, sourceId\)/);
    const main = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
    const handler = main.slice(main.indexOf("registerSafe('node-catalog-download'"), main.indexOf('function nodeErrorMessage'));
    assert.match(handler, /modelCatalog\.byId\(id\)/);
    assert.match(handler, /modelCatalog\.sourceOf\(id, sourceId\)/);
    assert.match(handler, /source\.url, entry\.filename, entry\.sha256/);
    assert.match(handler, /dialog\.showMessageBox/, 'an unpinned checksum needs a native confirmation');
});

// ---- badges for catalogue entries ----
const GiB = 1024 ** 3;
const ok = (json) => Promise.resolve({ status: 200, json });
function client({ gpus, models = [], health = { status: 'ok', model: '' } }) {
    return {
        health: () => ok(health),
        gpus: () => (gpus instanceof Error ? Promise.reject(gpus) : ok(gpus)),
        models: () => ok({ object: 'list', data: models }),
    };
}
const entries = [
    { id: 'small', filename: 'small.gguf', approx_size_bytes: 1 * GiB },
    { id: 'big', filename: 'big.gguf', approx_size_bytes: 32 * GiB },
];
const card16 = { gpus: [{ vendor: 'nvidia', index: 0, name: 'x', vram_total_mib: 16384, vram_free_mib: 15800, unified_memory: false }] };

test('evaluateCatalog: approximate size before download, real size after', async () => {
    const before = await va.evaluateCatalog(client({ gpus: card16 }), entries);
    assert.deepStrictEqual(before.map((x) => [x.id, x.badge, x.downloaded, x.approximate]),
        [['small', 'green', false, true], ['big', 'red', false, true]]);
    const after = await va.evaluateCatalog(client({ gpus: card16, models: [{ id: 'small.gguf', size_bytes: 1.5 * GiB }] }), entries);
    assert.deepStrictEqual([after[0].downloaded, after[0].approximate, after[0].size_bytes], [true, false, 1.5 * GiB]);
});

test('evaluateCatalog: GPU telemetry failure gives "unknown", never throws', async () => {
    const logs = [];
    const r = await va.evaluateCatalog(client({ gpus: new Error('timed out') }), entries, { log: (l) => logs.push(l) });
    assert.deepStrictEqual(r.map((x) => [x.badge, x.decision]), [['unknown', 'allow'], ['unknown', 'allow']]);
    assert.ok(logs.some((l) => /timed out/.test(l)));
});

// The recommended family (#302): Qwen3 Q4_K_M from unsloth, Apache-2.0.
// Digests and sizes from the Hugging Face Git LFS pointers, read 2026-12-23.
const QWEN3 = {
    '0.6b': ['ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a', 396705472],
    '1.7b': ['b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897', 1107409472],
    '4b': ['f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a', 2497281312],
    '8b': ['120307ba529eb2439d6c430d94104dabd578497bc7bfe7e322b5d9933b449bd4', 5027784512],
    '14b': ['5eaa0870bd81ed3b58a630a271234cfa604e43ffb3a19cd68e54a80dd9d52a66', 9001753984],
    '32b': ['8df67573b2c23484e02ec7af295e39bed7ee774f3771d5fda2978265b59370e7', 19762150048],
};

test('the recommended Qwen3 models carry their pinned digest, size and licence', () => {
    for (const [size, [sha, bytes]] of Object.entries(QWEN3)) {
        const e = cat.byId(`qwen3-${size}-q4_k_m`);
        assert.ok(e, size);
        assert.strictEqual(e.sha256, sha, size);
        assert.strictEqual(e.approx_size_bytes, bytes, size);
        assert.strictEqual(e.recommended, true, size);
        assert.strictEqual(e.licence, 'Apache-2.0', size);
        assert.strictEqual(e.docker.model, `qwen3-${size}`, size);
    }
});

test('every recommended model is pinned and has a licence', () => {
    const rec = cat.CATALOG.filter((e) => e.recommended);
    assert.ok(rec.length >= 6);
    for (const e of rec) {
        assert.match(e.sha256 || '', /^[0-9a-f]{64}$/, e.id);
        assert.ok(typeof e.licence === 'string' && e.licence, e.id);
    }
});
