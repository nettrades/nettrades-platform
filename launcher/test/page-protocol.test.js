'use strict';
// The page's own address (page-protocol.js): what is given out, and what isn't.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { PAGE_URL, named, answers } = require('../page-protocol');

const ROOT = path.join(__dirname, '..');
const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
const ask = (url, method = 'GET') => answers(ROOT)(new Request(url.replace('app:', 'http:'), { method }));

test('the page and everything that it names are given out, each with its type', async () => {
    const page = await ask(PAGE_URL);
    assert.strictEqual(page.status, 200);
    assert.strictEqual(page.headers.get('content-type'), 'text/html; charset=utf-8');
    assert.strictEqual(await page.text(), html);
    const files = named(html);
    // Every script and style of the page is among them, however it is written.
    const tags = (html.match(/<script\b[^>]*\bsrc\b/g) || []).length + (html.match(/<link\b[^>]*rel="stylesheet"/g) || []).length;
    assert.strictEqual([...files].filter((f) => /\.(js|css)$/.test(f)).length, tags);
    for (const file of files) {
        const r = await ask(`app://launcher/${file}`);
        assert.strictEqual(r.status, 200, file);
        assert.match(r.headers.get('content-type'), file.endsWith('.js') ? /^text\/javascript/ : file.endsWith('.css') ? /^text\/css/ : /^image\//);
        assert.strictEqual(r.headers.get('x-content-type-options'), 'nosniff');
    }
});

test('nothing else is given out', async () => {
    for (const url of ['app://launcher/', 'app://launcher/main.js', 'app://launcher/preload.js', 'app://launcher/package.json',
        'app://launcher/page/../main.js', 'app://launcher/%2e%2e/%2e%2e/etc/passwd', 'app://launcher/page/%2e%2e/main.js', 'app://launcher//etc/passwd',
        'app://launcher/..%2f..%2fetc%2fpasswd', 'app://other/index.html', 'app://launcher:81/index.html']) {
        assert.strictEqual((await ask(url)).status, 404, url);
    }
    assert.strictEqual((await ask(PAGE_URL, 'POST')).status, 404);
});

test('every picture that a screen shows is given out', async () => {
    const pictures = new Set();
    for (const file of [...named(html)].filter((f) => f.endsWith('.js'))) {
        const code = fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
        for (const [, picture] of code.matchAll(/\bsrc: '([\w./-]+)'/g)) pictures.add(picture);
    }
    assert.ok(pictures.has('mark.svg'), 'the logo');
    for (const picture of pictures) assert.strictEqual((await ask(`app://launcher/${picture}`)).status, 200, picture);
});
