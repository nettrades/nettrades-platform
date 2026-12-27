'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { read, mainSource, pageSource } = require('./page-source');

const names = (block) => {
    const text = read('preload.js');
    const at = text.indexOf(`const ${block} = {`);
    return [...text.slice(at, text.indexOf('\n};', at)).matchAll(/^ {4}(\w+): '([a-z-]+)',$/gm)].map((m) => [m[1], m[2]]);
};
const requests = names('REQUESTS');
const news = names('NEWS');
const main = mainSource().replace(/^\s*\/\/.*$/gm, '');
const page = pageSource();
// Some handlers are registered in a loop over words, such as `${action}-container`.
const made = ['start-container', 'stop-container', 'restart-container', 'install-wsl', 'install-ubuntu'];

test('the page reaches the main process only through the two lists of preload.js', () => {
    assert.ok(requests.length > 70, `${requests.length} requests`);
    const uses = [...read('preload.js').matchAll(/ipcRenderer\.(\w+)/g)].map((m) => m[1]).sort();
    assert.deepStrictEqual(uses, ['invoke', 'on', 'removeListener']);
});

test('every request has a handler, and every handler a request', () => {
    const handled = new Set([...main.matchAll(/registerSafe\(\s*'([^']+)'/g)].map((m) => m[1]).concat(made));
    const asked = requests.map(([, channel]) => channel);
    assert.deepStrictEqual(asked.filter((c) => !handled.has(c)), []);
    assert.deepStrictEqual([...handled].filter((c) => !asked.includes(c)), []);
    assert.doesNotMatch(main, /ipcMain\.on\(/, 'a message without an answer goes past registerSafe');
});

test('the page uses every request, and asks for nothing else', () => {
    const offered = [...requests, ...news].map(([name]) => name);
    const words = new Set([...page.matchAll(/\b\w+\b/g)].map((m) => m[0]));
    assert.deepStrictEqual(offered.filter((n) => !words.has(n)), []);
    const asked = [...page.matchAll(/(?:window|root)\.api\.(\w+)|\bask\('(\w+)'|store\.call\('(\w+)'/g)].map((m) => m[1] || m[2] || m[3]);
    assert.ok(asked.length > 80, `${asked.length} uses`);
    assert.deepStrictEqual([...new Set(asked)].filter((n) => !offered.includes(n)), []);
});

test('what the main process tells the page, it can hear', () => {
    const told = new Set([...main.matchAll(/\bsend\('([a-z-]+)'/g)].map((m) => m[1]));
    assert.deepStrictEqual([...told].filter((c) => !news.some(([, channel]) => channel === c)), []);
    assert.deepStrictEqual(news.filter(([, c]) => !told.has(c)), []);
});
