'use strict';
// Model search on Hugging Face (#308, part of #296). Recorded API answers;
// no network.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const hf = require('../hf-search');

const SHA = 'a'.repeat(40);
const OID = (c) => c.repeat(64);

// A fake fetchJson: answers by URL, records every URL asked for.
function fakeFetch(answers) {
    const asked = [];
    const fn = async (url) => {
        asked.push(url);
        if (!(url in answers)) throw new Error(`unexpected URL ${url}`);
        const a = answers[url];
        if (a instanceof Error) throw a;
        return a;
    };
    fn.asked = asked;
    return fn;
}

// The fields are named: the list leaves out "gated" unless asked for.
const EXPAND = '&expand%5B%5D=downloads&expand%5B%5D=likes&expand%5B%5D=tags&expand%5B%5D=gated&expand%5B%5D=private';
const SEARCH_URL = 'https://huggingface.co/api/models?search=qwen3&filter=gguf&sort=downloads&limit=30' + EXPAND;

test('search lists GGUF repositories with downloads, likes and licence, without gated or private ones', async () => {
    const fetchJson = fakeFetch({ [SEARCH_URL]: [
        { id: 'unsloth/Qwen3-8B-GGUF', downloads: 100, likes: 5, tags: ['gguf', 'license:apache-2.0'], gated: false, private: false },
        { id: 'meta/Gated-GGUF', downloads: 90, likes: 1, tags: ['license:other'], gated: 'manual', private: false },
        { id: 'someone/Private-GGUF', downloads: 80, likes: 1, tags: [], gated: false, private: true },
        { id: '../etc/passwd', downloads: 70, likes: 1, tags: [], gated: false, private: false },
        { id: 'x/NoLicence-GGUF', downloads: 60, likes: 0, tags: ['gguf'], gated: false, private: false },
        { id: 'x/GatedUnknown-GGUF', downloads: 50, likes: 0, tags: ['gguf'], private: false },
    ] });
    const r = await hf.search('qwen3', { fetchJson });
    assert.deepStrictEqual(r.map((x) => x.id), ['unsloth/Qwen3-8B-GGUF', 'x/NoLicence-GGUF']);
    assert.deepStrictEqual(r[0], { id: 'unsloth/Qwen3-8B-GGUF', downloads: 100, likes: 5, licence: 'apache-2.0' });
    assert.strictEqual(r[1].licence, null);
    assert.deepStrictEqual(fetchJson.asked, [SEARCH_URL]);
});

test('the search words are encoded and checked', async () => {
    const url = 'https://huggingface.co/api/models?search=llama%203%26x%3D1&filter=gguf&sort=downloads&limit=30' + EXPAND;
    const fetchJson = fakeFetch({ [url]: [] });
    assert.deepStrictEqual(await hf.search('  llama 3&x=1 ', { fetchJson }), []);
    for (const bad of ['', '   ', 'a'.repeat(101), undefined, null, 5, {}, ['qwen']]) {
        await assert.rejects(hf.search(bad, { fetchJson }), /search words/, JSON.stringify(bad));
    }
});

test('repository names must match the Hugging Face pattern', () => {
    for (const ok of ['unsloth/Qwen3-8B-GGUF', 'bartowski/Meta-Llama-3.1-8B-Instruct-GGUF', 'a/b', 'TheBloke/x.y_z-GGUF']) {
        assert.strictEqual(hf.validRepoId(ok), true, ok);
    }
    for (const bad of ['', 'noslash', 'a/b/c', '../x', 'a/..', 'a/.hidden', '-a/b', 'a b/c', 'a/b?x=1', 'a/b#f', 'a%2Fb/c', 'x'.repeat(97) + '/y', undefined, 5]) {
        assert.strictEqual(hf.validRepoId(bad), false, String(bad));
    }
});

test('only single-file GGUF models are offered', () => {
    for (const ok of ['Qwen3-8B-Q4_K_M.gguf', 'model.Q5_0.GGUF', 'Llama-3-8B-IQ4_XS.gguf']) assert.strictEqual(hf.isOfferedFile(ok), true, ok);
    for (const bad of ['Qwen3-8B-Q4_K_M-00001-of-00002.gguf', 'mmproj-F16.gguf', 'Qwen3-mmproj-model.gguf', 'sub/dir.gguf',
        'README.md', 'model.safetensors', '.gguf', '-x.gguf', 'a b.gguf']) {
        assert.strictEqual(hf.isOfferedFile(bad), false, bad);
    }
});

test('the quantisation is read from the file name', () => {
    assert.strictEqual(hf.quantOf('Qwen3-8B-Q4_K_M.gguf'), 'Q4_K_M');
    assert.strictEqual(hf.quantOf('model.Q5_0.gguf'), 'Q5_0');
    assert.strictEqual(hf.quantOf('Llama-IQ4_XS.gguf'), 'IQ4_XS');
    assert.strictEqual(hf.quantOf('Qwen3-8B-BF16.gguf'), 'BF16');
    assert.strictEqual(hf.quantOf('Qwen3-8B-Q8_0.gguf'), 'Q8_0');
    assert.strictEqual(hf.quantOf('plain.gguf'), null);
});

const INFO_URL = 'https://huggingface.co/api/models/unsloth/Qwen3-8B-GGUF';
const TREE_URL = `https://huggingface.co/api/models/unsloth/Qwen3-8B-GGUF/tree/${SHA}`;
const info = { id: 'unsloth/Qwen3-8B-GGUF', sha: SHA, gated: false, private: false, tags: ['license:apache-2.0'], cardData: { license: 'apache-2.0' } };
const tree = [
    { type: 'file', path: 'Qwen3-8B-Q4_K_M.gguf', size: 5027784512, lfs: { oid: OID('1'), size: 5027784512 } },
    { type: 'file', path: 'Qwen3-8B-Q8_0.gguf', size: 8709518912, lfs: { oid: OID('2'), size: 8709518912 } },
    { type: 'file', path: 'Qwen3-8B-Q4_K_M-00001-of-00002.gguf', size: 1, lfs: { oid: OID('3'), size: 1 } },
    { type: 'file', path: 'mmproj-F16.gguf', size: 1, lfs: { oid: OID('4'), size: 1 } },
    { type: 'file', path: 'NoLfs.gguf', size: 10 },
    { type: 'file', path: 'BadOid.gguf', size: 10, lfs: { oid: 'xyz', size: 10 } },
    { type: 'file', path: 'README.md', size: 100 },
    { type: 'directory', path: 'sub', size: 0 },
];

test('files: single GGUF files with size, SHA-256 and a URL at the repository commit', async () => {
    const fetchJson = fakeFetch({ [INFO_URL]: info, [TREE_URL]: tree });
    const r = await hf.files('unsloth/Qwen3-8B-GGUF', { fetchJson });
    assert.strictEqual(r.repo, 'unsloth/Qwen3-8B-GGUF');
    assert.strictEqual(r.licence, 'apache-2.0');
    assert.strictEqual(r.revision, SHA);
    assert.deepStrictEqual(r.files.map((f) => f.filename), ['Qwen3-8B-Q4_K_M.gguf', 'Qwen3-8B-Q8_0.gguf']);
    assert.deepStrictEqual(r.files[0], {
        filename: 'Qwen3-8B-Q4_K_M.gguf', size_bytes: 5027784512, sha256: OID('1'), quant: 'Q4_K_M',
        url: `https://huggingface.co/unsloth/Qwen3-8B-GGUF/resolve/${SHA}/Qwen3-8B-Q4_K_M.gguf`,
    });
    assert.deepStrictEqual(fetchJson.asked, [INFO_URL, TREE_URL]);
});

test('files: gated, private or malformed repositories are refused', async () => {
    for (const bad of [{ ...info, gated: 'auto' }, { ...info, private: true }, { ...info, sha: 'main' }, { ...info, sha: undefined }]) {
        const fetchJson = fakeFetch({ [INFO_URL]: bad, [TREE_URL]: tree });
        await assert.rejects(hf.files('unsloth/Qwen3-8B-GGUF', { fetchJson }), /gated|private|commit/, JSON.stringify(bad));
    }
    await assert.rejects(hf.files('../x', { fetchJson: fakeFetch({}) }), /repository name/);
});

test('pick: a download only for a file in the listing the main process fetched', async () => {
    const fetchJson = fakeFetch({ [INFO_URL]: info, [TREE_URL]: tree });
    const f = await hf.pick('unsloth/Qwen3-8B-GGUF', 'Qwen3-8B-Q8_0.gguf', { fetchJson });
    assert.strictEqual(f.sha256, OID('2'));
    assert.strictEqual(f.url, `https://huggingface.co/unsloth/Qwen3-8B-GGUF/resolve/${SHA}/Qwen3-8B-Q8_0.gguf`);
    for (const bad of ['mmproj-F16.gguf', 'Qwen3-8B-Q4_K_M-00001-of-00002.gguf', 'NoLfs.gguf', 'Other.gguf', '../x.gguf', 5]) {
        await assert.rejects(hf.pick('unsloth/Qwen3-8B-GGUF', bad, { fetchJson: fakeFetch({ [INFO_URL]: info, [TREE_URL]: tree }) }),
            /not offered|file name/, String(bad));
    }
});

test('fetchJson refuses anything but https://huggingface.co', async () => {
    for (const url of ['http://huggingface.co/api/models', 'https://huggingface.co.evil.example/api', 'https://evil.example/api',
        'https://user:pw@huggingface.co/api', 'file:///etc/passwd']) {
        await assert.rejects(hf.makeFetchJson({ fetch: async () => { throw new Error('should not be called'); } })(url), /huggingface\.co/, url);
    }
});

test('fetchJson: time-out, status, size limit and no redirects', async () => {
    const seen = [];
    const okFetch = async (url, opts) => {
        seen.push(opts);
        return { ok: true, status: 200, headers: { get: () => null }, text: async () => '[1,2]' };
    };
    assert.deepStrictEqual(await hf.makeFetchJson({ fetch: okFetch })('https://huggingface.co/api/models?x=1'), [1, 2]);
    assert.strictEqual(seen[0].redirect, 'error');
    assert.ok(seen[0].signal, 'a time-out signal is passed');
    const status = async () => ({ ok: false, status: 404, headers: { get: () => null }, text: async () => '' });
    await assert.rejects(hf.makeFetchJson({ fetch: status })('https://huggingface.co/api/x'), /HTTP 404/);
    const big = async () => ({ ok: true, status: 200, headers: { get: () => null }, text: async () => 'x'.repeat(hf.MAX_ANSWER_BYTES + 1) });
    await assert.rejects(hf.makeFetchJson({ fetch: big })('https://huggingface.co/api/x'), /too large/);
    const declared = async () => ({ ok: true, status: 200, headers: { get: (h) => (h === 'content-length' ? String(hf.MAX_ANSWER_BYTES + 1) : null) }, text: async () => '[]' });
    await assert.rejects(hf.makeFetchJson({ fetch: declared })('https://huggingface.co/api/x'), /too large/);
});

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

test('main.js: search, files and download go through hf-search.js and the setting', () => {
    const main = require('./page-source').mainSource();
    for (const ch of ['hf-search', 'hf-files', 'hf-download', 'hf-search-settings-get', 'hf-search-settings-set']) {
        assert.match(main, new RegExp(`registerSafe\\('${ch}'`), ch);
    }
    assert.match(main, /modelSearchEnabled/);
    // The download takes its URL and SHA-256 from hfSearch.pick, never from the page.
    assert.match(main, /hfSearch\.pick\(/);
    assert.ok(JSON.parse(read('package.json')).build.files.includes('hf-search.js'));
    const preload = read('preload.js');
    assert.ok(require('./page-source').offers('hfSearch', 'hf-search'));
    assert.ok(require('./page-source').offers('hfFiles', 'hf-files'));
    assert.ok(require('./page-source').offers('hfDownload', 'hf-download'));
});

test('the page says that the search words go to Hugging Face, at the box and in Settings', () => {
    const view = read('models-view.js');
    assert.match(view, /'Press Enter to search Hugging Face \(United States\) too\. Only the words you type are sent there\.'/);
    // Typing filters our own list and sends nothing: only the form does, once.
    assert.strictEqual((view.match(/'hfSearch'/g) || []).length, 1);
    assert.match(view, /form\.addEventListener\('submit', async \(e\) => \{[\s\S]{0,500}'hfSearch'/);
    assert.match(require('./page-source').pageSource(), /When you search for a model, the words that you type are sent there\. When this is off, nothing is sent/);
});
