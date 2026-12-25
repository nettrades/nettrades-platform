'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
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

// Digest and size of every model, from launcher/build-scripts/model-pins.js,
// which reads them from both sites; read 2026-12-24.
const PINS = {
    'qwen3.5-0.8b-q4_k_m': ['bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517', 532517120],
    'qwen3.5-2b-q4_k_m': ['aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223', 1280835840],
    'qwen3.5-4b-q4_k_m': ['00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4', 2740937888],
    'gemma-4-e4b-it-qat-q4_0': ['676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee', 5154941280],
    'qwen3.5-9b-q4_k_m': ['03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8', 5680522464],
    'gemma-4-12b-it-qat-q4_0': ['93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b', 6975879296],
    'gemma-4-26b-a4b-it-qat-q4_0': ['3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d', 14439363584],
    'qwen4-35b-a3b-q4_k_m': ['f471cd0986419792f35f7f8459f710490375c91eec7960a3a72bbde8fd50b88b', 36078191840],
    'muse-glimmer-1.5-30b-int4': ['ded20b3bb3e98b9872a53e6e4c59b4b2e4c77d793c9559ac5c534d415addeb91', 15686273440],
    'nanbeige4.3-3b-q4_k_m': ['13e6af49c47760a4f05cb438ca6d0828ff351f937e9f3fd78ae87a54b23c67d8', 2793675360],
};
// Who may publish a file of the catalogue: the maker itself, or a publisher
// of GGUF conversions that many people use.
const PUBLISHERS = ['google', 'meta-models', 'Nanbeige', 'lmstudio-community', 'unsloth'];

test('every model comes from a known publisher, at a fixed commit of the same repository on both sites', () => {
    for (const e of cat.CATALOG) {
        assert.ok(PUBLISHERS.includes(e.repo.split('/')[0]), `${e.id}: ${e.repo}`);
        assert.deepStrictEqual(e.sources.map((x) => x.id), ['huggingface', 'modelscope'], e.id);
        const [hf, ms] = e.sources.map((x) => x.url);
        // Not "main": a file the publisher uploads again later must not
        // break the download of the one that is pinned here.
        const at = (base, url) => {
            const rest = url.startsWith(`${base}${e.repo}/resolve/`) ? url.slice(`${base}${e.repo}/resolve/`.length) : '';
            assert.match(rest, /^[0-9a-f]{40}\/[^/]+$/, `${e.id}: ${url}`);
            assert.ok(rest.endsWith(`/${e.filename}`), url);
        };
        at('https://huggingface.co/', hf);
        at('https://www.modelscope.cn/models/', ms);
    }
});

test('every model is pinned to its digest and size, and none is missing here', () => {
    assert.deepStrictEqual(cat.CATALOG.map((e) => e.id).sort(), Object.keys(PINS).sort());
    for (const e of cat.CATALOG) assert.deepStrictEqual([e.sha256, e.approx_size_bytes], PINS[e.id], e.id);
});

test('every model says who made it, under which licence, and what it is good for', () => {
    for (const e of cat.CATALOG) {
        assert.match(e.maker, /^[A-Z][^()]+ \((United States|China)\)$/, `${e.id}: maker and country`);
        assert.strictEqual(e.licence, 'Apache-2.0', `${e.id}: commercial use must be allowed`);
        assert.match(e.about, /^[A-Z].{20,140}\.$/, e.id);
    }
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
    const script = path.join(__dirname, '..', '..', 'scripts', 'download-model.sh');
    const ask = (name) => spawnSync('bash', [script, '--model', name, '--print-sources'], { encoding: 'utf8', timeout: 30000 });
    for (const e of [...cat.CATALOG, ...cat.DOCKER_ONLY]) {
        const r = ask(e.docker.model);
        assert.strictEqual(r.status, 0, `${e.id}: ${r.stdout}${r.stderr}`);
        assert.match(e.docker.format, /^(gguf|hf)$/, e.id);
    }
    const bad = ask('no-such-model');
    assert.notStrictEqual(bad.status, 0);
    // The message lists what there is.
    for (const e of cat.CATALOG) assert.ok(bad.stdout.includes(e.docker.model), `${e.docker.model} is not in: ${bad.stdout}`);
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

test('the Models screen and the welcome show the maker, the licence and what a model is good for', () => {
    const main = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
    const page = fs.readFileSync(path.join(__dirname, '..', 'page.js'), 'utf8');
    const models = fs.readFileSync(path.join(__dirname, '..', 'models-view.js'), 'utf8');
    const between = (s, from, to) => { const a = s.indexOf(from); assert.ok(a >= 0, from); return s.slice(a, s.indexOf(to, a)); };
    for (const handler of [between(main, "registerSafe('node-catalog', ", 'const dockerOnly'), between(main, "registerSafe('first-run-get'", 'recommendation: {')]) {
        for (const field of ['maker', 'about', 'licence']) assert.match(handler, new RegExp(`${field}: `), `${field} is not sent to the page`);
    }
    const welcome = between(page, 'function renderWelcome(', "document.createElement('select')");
    assert.match(welcome, /modelBy\(entry\)/);
    assert.match(welcome, /entry\.about/);
    // A row says what it is good for and who made it, with the country; the
    // licence is in its details.
    const row = between(models, 'function entryRow(', 'return li;');
    assert.match(row, /put\(parts\.about, e\.about\)/);
    assert.match(row, /facts\(parts, e\.suit, \[e\.maker\]\)/);
    assert.match(row, /\.\.\.madeBy\(e\)/);
    assert.match(models, /const madeBy = \(m\) => \[\['Made by', m\.maker\], \['Licence', m\.licence\]\];/);
    const { modelBy } = require('../models-view');
    const gemma = cat.CATALOG.find((e) => e.id === 'gemma-4-12b-it-qat-q4_0');
    assert.strictEqual(modelBy(gemma), `${gemma.maker}, licence ${gemma.licence}`);
    // Set as text, like everything else in a row.
    assert.doesNotMatch(models, /innerHTML|insertAdjacentHTML|outerHTML/);
});

test('what a model is good for does not say where it runs: model-fit.js says that for each computer', () => {
    for (const e of cat.CATALOG) assert.doesNotMatch(e.about, /\d+ GB/, e.id);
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

// What a model reads for each word decides how fast it answers from ordinary
// memory; what stays in ordinary memory never has to fit a graphics card.
test('the figures behind the advice: read for each word, and kept in ordinary memory', () => {
    const e = (id) => cat.byId(id);
    // Mixtures of experts read a small part of the file.
    for (const id of ['gemma-4-26b-a4b-it-qat-q4_0', 'qwen4-35b-a3b-q4_k_m']) {
        assert.ok(e(id).read_bytes > 1 * GiB && e(id).read_bytes < 3 * GiB, id);
    }
    // A looped model reads its layers more than once.
    assert.ok(e('nanbeige4.3-3b-q4_k_m').read_bytes > e('nanbeige4.3-3b-q4_k_m').approx_size_bytes);
    // Lookup tables: 2.2 GB of Gemma 4 E4B, 13.1 GB of Qwen4 35B A3B.
    assert.strictEqual(e('gemma-4-e4b-it-qat-q4_0').table_bytes, 2312110080);
    assert.strictEqual(e('qwen4-35b-a3b-q4_k_m').table_bytes, 14080315392);
    for (const x of cat.CATALOG) assert.ok(!x.table_bytes || x.table_bytes < x.approx_size_bytes, x.id);
});

test('every recommended model is pinned and has a licence', () => {
    const rec = cat.CATALOG.filter((e) => e.recommended);
    assert.ok(rec.length >= 6);
    for (const e of rec) {
        assert.match(e.sha256 || '', /^[0-9a-f]{64}$/, e.id);
        assert.ok(typeof e.licence === 'string' && e.licence, e.id);
    }
});
