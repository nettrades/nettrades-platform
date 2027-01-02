'use strict';
// launcher/build-scripts/model-pins.js, the maintainer's tool for the model
// catalogue. Recorded answers; no network.
const test = require('node:test');
const assert = require('node:assert');
const { pins, check } = require('../build-scripts/model-pins');
const cat = require('../model-catalog');

const HF_COMMIT = 'a'.repeat(40);
const MS_COMMIT = 'b'.repeat(40);

function sites(entry, { sha = entry.sha256, size = entry.approx_size_bytes, msSha = sha, seeing = entry.pictures } = {}) {
    // The model, and its file for pictures when it has one (#933).
    const files = [[entry.filename, size, sha, msSha], ...(seeing ? [[seeing.file, seeing.approx_size_bytes, seeing.sha256, seeing.sha256]] : [])];
    const answers = {
        [`https://huggingface.co/api/models/${entry.repo}`]: { id: entry.repo, sha: HF_COMMIT, gated: false, private: false, tags: ['license:apache-2.0'] },
        [`https://huggingface.co/api/models/${entry.repo}/tree/${HF_COMMIT}`]: files.map(([path, bytes, oid]) => ({ type: 'file', path, size: bytes, lfs: { oid, size: bytes } })),
        [`https://www.modelscope.cn/api/v1/models/${entry.repo}/repo/files?Revision=master&Recursive=true`]:
            { Success: true, Data: { Files: files.map(([Path, Size, , Sha256]) => ({ Type: 'blob', Path, Size, Sha256, Revision: MS_COMMIT })) } },
    };
    const get = async (url) => { if (!(url in answers)) throw new Error(`unexpected ${url}`); return answers[url]; };
    return { hf: get, ms: get };
}

test('prints what the catalogue needs, from both sites', async () => {
    const e = cat.byId('gemma-4-12b-it-qat-q4_0');
    assert.deepStrictEqual(await pins(e.repo, e.filename, sites(e)), { repo: e.repo, file: e.filename, hf: HF_COMMIT, ms: MS_COMMIT,
        sha256: e.sha256, bytes: e.approx_size_bytes, licence: 'apache-2.0' });
});

test('stops when ModelScope has another file under the same name', async () => {
    const e = cat.byId('gemma-4-12b-it-qat-q4_0');
    await assert.rejects(pins(e.repo, e.filename, sites(e, { msSha: 'c'.repeat(64) })), /does not have this exact file/);
});

test('--check reports a file the publisher has replaced, and is quiet about one that is unchanged', async () => {
    for (const e of cat.CATALOG) assert.deepStrictEqual(await check(e, sites(e)), [], e.id);
    const e = cat.CATALOG[0];
    assert.match((await check(e, sites(e, { sha: 'd'.repeat(64) }))).join(), /has changed: SHA-256 d{64}/);
    assert.match((await check(e, sites(e, { size: 5 }))).join(), /has changed: 5 bytes/);
    assert.match((await check(e, sites(e, { seeing: { ...e.pictures, sha256: 'e'.repeat(64) } }))).join(), /^mmproj-F16\.gguf: .* has changed: SHA-256 e{64}$/);
});
