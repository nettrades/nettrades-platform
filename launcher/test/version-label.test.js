'use strict';
// versionLabel lives in index.html's inline script (the renderer has no
// require), so the test reads it out of the page and runs it in a sandbox.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const src = html.match(/^\s*function versionLabel\(v\) \{.*\}$/m);

test('index.html defines versionLabel on one line', () => {
    assert.ok(src, 'function versionLabel(v) { ... } not found in index.html');
});

const versionLabel = vm.runInNewContext(`${src[0]}; versionLabel`);

test('release versions get a v prefix', () => {
    assert.strictEqual(versionLabel('1.0.0'), 'v1.0.0');
    assert.strictEqual(versionLabel('0.4.1-rc.2'), 'v0.4.1-rc.2');
    assert.strictEqual(versionLabel('2.0'), 'v2.0');
});

test('git describe output and dev builds are shown unchanged', () => {
    assert.strictEqual(versionLabel('f2d74f2'), 'f2d74f2');
    assert.strictEqual(versionLabel('327adbe'), '327adbe'); // a hash that starts with a digit
    assert.strictEqual(versionLabel('1234567'), '1234567');
    assert.strictEqual(versionLabel('f2d74f2-dirty'), 'f2d74f2-dirty');
    assert.strictEqual(versionLabel('dev'), 'dev');
    assert.strictEqual(versionLabel('v1.2.0'), 'v1.2.0'); // a tag that already has the v
});

test('a missing version is a question mark', () => {
    assert.strictEqual(versionLabel(''), '?');
    assert.strictEqual(versionLabel(undefined), '?');
    assert.strictEqual(versionLabel(null), '?');
});

test('every version label in the page goes through versionLabel', () => {
    const rest = html.replace(src[0], '');
    assert.doesNotMatch(rest, /`v\$\{/, 'a template literal still prefixes "v" by hand');
});
