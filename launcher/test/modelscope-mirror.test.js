'use strict';
// The same file on ModelScope for a Hugging Face model (#313). Recorded API
// answers; no network.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const ms = require('../modelscope-mirror');

const OID = 'ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a';
const REV = '6091bc857fe0dffa19c581a7ccc7def1b126ff54';
const REPO = 'unsloth/Qwen3-0.6B-GGUF';
const FILE = { filename: 'Qwen3-0.6B-Q4_K_M.gguf', sha256: OID, size_bytes: 396705472 };
const LIST_URL = `https://www.modelscope.cn/api/v1/models/${REPO}/repo/files?Revision=master&Recursive=true`;

// The shape ModelScope answered on 2026-12-23 (fields trimmed).
function listing(files) {
    return { Code: 200, Success: true, Data: { Files: files } };
}
const GOOD = { Name: FILE.filename, Path: FILE.filename, Type: 'blob', Size: FILE.size_bytes, Sha256: OID, Revision: REV };

function fakeFetch(answer) {
    const asked = [];
    const fn = async (url) => { asked.push(url); if (answer instanceof Error) throw answer; return answer; };
    fn.asked = asked;
    return fn;
}

test('the same file: a URL at its ModelScope commit, nothing else asked', async () => {
    const fetchJson = fakeFetch(listing([{ Name: '.gitattributes', Path: '.gitattributes', Type: 'blob', Size: 3636, Sha256: 'f'.repeat(64), Revision: REV }, GOOD]));
    const m = await ms.mirrorOf(REPO, FILE, { fetchJson });
    assert.deepStrictEqual(fetchJson.asked, [LIST_URL]);
    assert.deepStrictEqual(m, {
        url: `https://www.modelscope.cn/models/${REPO}/resolve/${REV}/Qwen3-0.6B-Q4_K_M.gguf`,
        revision: REV,
    });
});

test('a file whose SHA-256 or size differs from Hugging Face is not offered', async () => {
    for (const bad of [
        { ...GOOD, Sha256: 'b'.repeat(64) },
        { ...GOOD, Sha256: OID.toUpperCase().replace(/./, 'B') },
        { ...GOOD, Size: FILE.size_bytes + 1 },
        { ...GOOD, Size: String(FILE.size_bytes) },
        { ...GOOD, Sha256: undefined },
    ]) {
        await assert.rejects(ms.mirrorOf(REPO, FILE, { fetchJson: fakeFetch(listing([bad])) }), /does not have this exact file/, JSON.stringify(bad));
    }
});

test('a missing file, a folder entry or a bad commit is not offered', async () => {
    for (const files of [[], [{ ...GOOD, Path: `sub/${FILE.filename}` }], [{ ...GOOD, Type: 'tree' }],
        [{ ...GOOD, Revision: 'master' }], [{ ...GOOD, Revision: undefined }]]) {
        await assert.rejects(ms.mirrorOf(REPO, FILE, { fetchJson: fakeFetch(listing(files)) }), /does not have this exact file/, JSON.stringify(files));
    }
});

test('an answer that is not a successful listing is refused', async () => {
    for (const a of [{ Code: 10010205001, Success: false, Message: 'record not found' }, null, [], { Success: true }, { Success: true, Data: { Files: 'x' } }]) {
        await assert.rejects(ms.mirrorOf(REPO, FILE, { fetchJson: fakeFetch(a) }), /ModelScope/, JSON.stringify(a));
    }
});

test('bad input is refused before anything is sent', async () => {
    const fetchJson = fakeFetch(listing([GOOD]));
    for (const [repo, file] of [['../etc', FILE], ['a/b/c', FILE], [REPO, { ...FILE, sha256: 'x' }],
        [REPO, { ...FILE, filename: '../x.gguf' }], [REPO, { ...FILE, size_bytes: -1 }], [REPO, null]]) {
        await assert.rejects(ms.mirrorOf(repo, file, { fetchJson }), /invalid/, `${repo} ${JSON.stringify(file)}`);
    }
    assert.deepStrictEqual(fetchJson.asked, []);
});

test('fetchJson asks https://www.modelscope.cn only', async () => {
    for (const url of ['http://www.modelscope.cn/api', 'https://modelscope.cn/api', 'https://www.modelscope.cn.evil.example/api',
        'https://u:p@www.modelscope.cn/api', 'https://www.modelscope.cn:8443/api', 'https://huggingface.co/api']) {
        await assert.rejects(ms.makeFetchJson({ fetch: async () => { throw new Error('should not be called'); } })(url), /www\.modelscope\.cn/, url);
    }
});

test('fetchJson: time-out, status, size limit and no redirects', async () => {
    const seen = [];
    const ok = async (url, opts) => { seen.push(opts); return { ok: true, status: 200, headers: { get: () => null }, text: async () => '{"a":1}' }; };
    assert.deepStrictEqual(await ms.makeFetchJson({ fetch: ok })(LIST_URL), { a: 1 });
    assert.strictEqual(seen[0].redirect, 'error');
    assert.ok(seen[0].signal, 'a time-out signal is passed');
    const status = async () => ({ ok: false, status: 404, headers: { get: () => null }, text: async () => '' });
    await assert.rejects(ms.makeFetchJson({ fetch: status })(LIST_URL), /ModelScope answered HTTP 404/);
    const big = async () => ({ ok: true, status: 200, headers: { get: () => null }, text: async () => 'x'.repeat(ms.MAX_ANSWER_BYTES + 1) });
    await assert.rejects(ms.makeFetchJson({ fetch: big })(LIST_URL), /too large/);
});

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

test('main.js: a ModelScope download from model search keeps the Hugging Face SHA-256 and the search setting', () => {
    const main = require('./page-source').mainSource();
    assert.match(main, /require\('\.\.\/modelscope-mirror'\)/);
    const start = main.indexOf("registerSafe('hf-download'");
    const body = main.slice(start, main.indexOf('registerSafe(', start + 10));
    // The setting is checked first: with model search off, neither site is asked.
    assert.ok(body.indexOf('modelSearchEnabled()') < body.indexOf('hfSearch.pick('));
    assert.ok(body.indexOf('hfSearch.pick(') < body.indexOf('modelscopeMirror.mirrorOf('));
    assert.match(body, /downloadSites\.validSite\(/);
    // The checksum always comes from the Hugging Face listing.
    assert.match(body, /c\.download\(url, f\.filename, f\.sha256, false\)/);
    assert.ok(JSON.parse(read('package.json')).build.files.includes('modelscope-mirror.js'));
});
