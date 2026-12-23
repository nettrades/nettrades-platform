'use strict';
// Download sites (#313, part of #296): which site a model comes from, the
// person's preferences, and what happens after a failed download.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const sites = require('../download-sites');
const catalog = require('../model-catalog');
const { pageSource } = require('./page-source');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const HF = { id: 'huggingface', label: 'Hugging Face' };
const MS = { id: 'modelscope', label: 'ModelScope' };

test('the two sites are named with the country of the company that runs them', () => {
    assert.deepStrictEqual(Object.keys(sites.SITES).sort(), ['huggingface', 'modelscope']);
    assert.strictEqual(sites.siteLabel('huggingface'), 'Hugging Face (United States)');
    assert.strictEqual(sites.siteLabel('modelscope'), 'ModelScope (China)');
    assert.strictEqual(sites.siteLabel('elsewhere'), 'elsewhere');
    assert.ok(sites.validSite('modelscope'));
    for (const bad of ['', 'ModelScope', 'evil', null, undefined, 1, {}]) assert.ok(!sites.validSite(bad), String(bad));
});

test('preferences: Hugging Face first and no automatic retry, unless chosen', () => {
    assert.deepStrictEqual(sites.DEFAULTS, { preferred: 'huggingface', autoFallback: false });
    assert.deepStrictEqual(sites.normalisePrefs(undefined), sites.DEFAULTS);
    assert.deepStrictEqual(sites.normalisePrefs({ preferred: 'modelscope', autoFallback: true }), { preferred: 'modelscope', autoFallback: true });
    // Anything that is not exactly true leaves the automatic retry off.
    assert.deepStrictEqual(sites.normalisePrefs({ preferred: 'evil', autoFallback: 'yes' }), sites.DEFAULTS);
    assert.deepStrictEqual(sites.normalisePrefs({ preferred: 'modelscope', autoFallback: 1 }), { preferred: 'modelscope', autoFallback: false });
});

test('validPrefs accepts only a known site and a true/false retry', () => {
    assert.ok(sites.validPrefs({ preferred: 'huggingface', autoFallback: false }));
    for (const bad of [null, 'x', {}, { preferred: 'evil', autoFallback: false }, { preferred: 'modelscope', autoFallback: 'no' },
        { preferred: 'modelscope' }]) {
        assert.ok(!sites.validPrefs(bad), JSON.stringify(bad));
    }
});

test('the preferred site comes first; nothing is dropped or changed', () => {
    const src = [HF, MS];
    assert.deepStrictEqual(sites.orderSources(src, 'modelscope').map((s) => s.id), ['modelscope', 'huggingface']);
    assert.deepStrictEqual(sites.orderSources(src, 'huggingface').map((s) => s.id), ['huggingface', 'modelscope']);
    assert.deepStrictEqual(sites.orderSources(src, 'evil').map((s) => s.id), ['huggingface', 'modelscope']);
    assert.deepStrictEqual(src.map((s) => s.id), ['huggingface', 'modelscope'], 'the input is not reordered');
    assert.strictEqual(sites.orderSources(src, 'modelscope')[0], MS, 'the same source objects');
});

test('after a failure with the retry off, the other site is offered, never started', () => {
    const plan = sites.afterFailure({ sources: [HF, MS], tried: ['huggingface'], prefs: sites.DEFAULTS });
    assert.deepStrictEqual(plan, { action: 'offer', source: MS });
});

test('with the retry on, exactly one automatic second attempt', () => {
    const prefs = { preferred: 'huggingface', autoFallback: true };
    assert.deepStrictEqual(sites.afterFailure({ sources: [HF, MS], tried: ['huggingface'], prefs }), { action: 'auto', source: MS });
    // The second site failed too: every site has been tried.
    assert.deepStrictEqual(sites.afterFailure({ sources: [HF, MS], tried: ['huggingface', 'modelscope'], prefs }), { action: 'none', source: null });
    // A third site would be offered, not started: only one automatic attempt.
    const third = { id: 'third', label: 'Third' };
    assert.deepStrictEqual(sites.afterFailure({ sources: [HF, MS, third], tried: ['huggingface', 'modelscope'], prefs }),
        { action: 'offer', source: third });
});

test('a model on one site only has nothing to offer', () => {
    assert.deepStrictEqual(sites.afterFailure({ sources: [HF], tried: ['huggingface'], prefs: sites.DEFAULTS }), { action: 'none', source: null });
    assert.deepStrictEqual(sites.afterFailure({ sources: undefined, tried: ['huggingface'], prefs: sites.DEFAULTS }), { action: 'none', source: null });
});

test('every catalogue model is on both sites, under one pinned SHA-256', () => {
    for (const e of catalog.CATALOG) {
        assert.deepStrictEqual(e.sources.map((s) => s.id).sort(), ['huggingface', 'modelscope'], e.id);
        assert.match(e.sha256, /^[0-9a-f]{64}$/, e.id);
        for (const s of e.sources) {
            const host = new URL(s.url).hostname;
            assert.strictEqual(host, s.id === 'modelscope' ? 'www.modelscope.cn' : 'huggingface.co', `${e.id} ${s.id}`);
            assert.ok(s.url.endsWith(`/${e.filename}`), `${e.id} ${s.id} downloads ${e.filename}`);
        }
    }
});

test('main.js: the preferences are stored, read safely and checked', () => {
    const main = read('main.js');
    assert.match(main, /require\('\.\/download-sites'\)/);
    for (const ch of ['download-sites-get', 'download-sites-set']) assert.match(main, new RegExp(`registerSafe\\('${ch}'`), ch);
    assert.match(main, /downloadSites\.validPrefs\(/);
    assert.match(main, /downloadSites\.normalisePrefs\(/);
    const preload = read('preload.js');
    assert.match(preload, /downloadSitesGet: \(\) => ipcRenderer\.invoke\('download-sites-get'\)/);
    assert.match(preload, /downloadSitesSet: \(prefs\) => ipcRenderer\.invoke\('download-sites-set', prefs\)/);
});

test('the page loads download-sites.js before page.js, and it is packaged', () => {
    const html = read('index.html');
    const a = html.indexOf('<script src="download-sites.js"></script>');
    const b = html.indexOf('<script src="page.js"></script>');
    assert.ok(a > 0 && a < b, 'download-sites.js is loaded before page.js');
    assert.ok(JSON.parse(read('package.json')).build.files.includes('download-sites.js'));
});

test('page: the plan decides, the site is named with its country, and Settings show both choices', () => {
    const page = pageSource();
    assert.match(page, /DownloadSites\.afterFailure\(/);
    assert.match(page, /DownloadSites\.orderSources\(/);
    assert.match(page, /DownloadSites\.siteLabel\(/);
    assert.match(page, /id="settings-download-site"/);
    assert.match(page, /id="settings-download-fallback"/);
    // The retry is off unless chosen: the checkbox is not checked in the markup.
    assert.doesNotMatch(page, /id="settings-download-fallback"[^>]*checked/);
    assert.match(page, /same SHA-256/);
});
