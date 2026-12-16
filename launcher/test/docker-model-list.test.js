'use strict';
// Models in the Docker stack folder (listModels() in main.js) are files on
// disk: they are downloaded, and listModels() sets no `status`. The page
// labelled them "downloaded" but offered a Download button, because the
// button tested model.status === 'downloaded' (screenshot, 16 Dec 2026).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const block = html.slice(html.indexOf('state.models.forEach(model => {'), html.indexOf('state.models.forEach(model => {') + 2500);

test('a model in the Docker folder with no status counts as downloaded for the label AND the button', () => {
    assert.doesNotMatch(block, /model\.status === 'downloaded'/, 'the button must use the same default as the label');
    assert.match(block, /const status = model\.status \|\| 'downloaded'/);
});

test('Docker-folder models are drawn as cards like the other model lists', () => {
    assert.match(block, /item\.className = 'card model-item'/);
});
