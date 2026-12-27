// =============================================================================
// FILE: launcher/test/model-source.test.js
// PURPOSE:
//   #310: the organisation decides where an enrolled NODE gets models. The
//   daemon's GET /v1/policy reports model_source: internet (Hugging Face
//   search and the catalogue), catalogue (the catalogue only) or cache (the
//   Coordinator's model cache only). Checks:
//     - model-source.js: what each source allows, the strictest when the
//       policy can't be read, and the words shown;
//     - main.js: every handler that starts a NODE download asks the gate
//       first, with the right kind of source;
//     - the Models screen: no download buttons when the source doesn't allow
//       them, and the organisation's rule in words (model-source-screen.js
//       looks at it; models-store.test.js has every source).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const ms = require('../model-source');

const ok = (src) => ({ success: true, data: { model_source: src, enrolled: true } });

test('what each source allows', () => {
    assert.deepStrictEqual(ms.SOURCES, ['internet', 'catalogue', 'cache']);
    assert.ok(ms.allows('internet', 'internet'));
    assert.ok(ms.allows('internet', 'catalogue'));
    assert.ok(!ms.allows('catalogue', 'internet'));
    assert.ok(ms.allows('catalogue', 'catalogue'));
    assert.ok(!ms.allows('cache', 'catalogue'));
    assert.ok(!ms.allows('cache', 'internet'));
    assert.ok(!ms.allows('nonsense', 'catalogue'));
});

test('the source in force; anything unreadable is cache only', () => {
    assert.strictEqual(ms.inForce(ok('internet')), 'internet');
    assert.strictEqual(ms.inForce(ok('catalogue')), 'catalogue');
    for (const r of [null, undefined, { success: false, error: 'down' }, { success: true }, { success: true, data: {} },
        ok('everything'), ok(''), ok(3)]) {
        assert.strictEqual(ms.inForce(r), 'cache', JSON.stringify(r));
    }
});

test('a refusal names the organisation and what is allowed', () => {
    assert.strictEqual(ms.refusal('internet', 'internet'), null);
    assert.strictEqual(ms.refusal('catalogue', 'catalogue'), null);
    const cat = ms.refusal('catalogue', 'internet');
    assert.match(cat, /organisation/);
    assert.match(cat, /NETTRADES catalogue/);
    const cache = ms.refusal('cache', 'catalogue');
    assert.match(cache, /organisation/);
    assert.match(cache, /model cache/);
    assert.match(ms.describe('cache'), /model cache/);
    assert.match(ms.describe('catalogue'), /catalogue/);
    assert.match(ms.describe('internet'), /Hugging Face/);
});

const main = require('./page-source').mainSource();

function handlerBody(name) {
    const start = main.indexOf(`registerSafe('${name}'`);
    assert.ok(start >= 0, `${name} handler not found`);
    const next = main.indexOf('\nregisterSafe(', start + 1);
    return main.slice(start, next < 0 ? undefined : next);
}

test('every NODE download handler asks the gate first', () => {
    const wants = { 'node-catalog-download': "'catalogue'", 'hf-download': "'internet'" };
    for (const [name, want] of Object.entries(wants)) {
        const body = handlerBody(name);
        const gate = body.indexOf(`modelSourceGate(${want})`);
        const dl = body.indexOf('.download(');
        assert.ok(gate >= 0, `${name} must call modelSourceGate(${want})`);
        assert.ok(dl > gate, `${name} must ask the gate before it downloads`);
    }
    // Model search asks Hugging Face before anything is downloaded: under
    // catalogue only or cache only it must not reach the internet at all.
    for (const name of ['hf-search', 'hf-files', 'hf-download']) {
        const body = handlerBody(name);
        const gate = body.indexOf("modelSourceGate('internet')");
        const net = body.search(/hfSearch\.(search|files|pick)\(/);
        assert.ok(gate >= 0 && net > gate, `${name} must ask the gate before it calls Hugging Face`);
    }
    // Continuing a download asks the site for more: the same gate, for our
    // catalogue or for anything else.
    const resume = handlerBody('node-download-resume');
    const gate = resume.indexOf("modelSourceGate(ours ? 'catalogue' : 'internet')");
    assert.ok(gate >= 0 && resume.indexOf('if (refused) return refused;') > gate, 'a refusal ends it');
    assert.ok(resume.indexOf('.downloadResume(') > resume.indexOf('if (refused) return refused;'), 'the gate is asked first');
    // No other handler starts or continues a NODE download without the gate.
    const re = /registerSafe\('([\w-]+)'/g;
    const found = [];
    let m;
    while ((m = re.exec(main))) {
        const body = handlerBody(m[1]);
        if (!/\bc\.(download|downloadResume)\(/.test(body)) continue;
        found.push(m[1]);
        assert.match(body, /modelSourceGate\(/, `${m[1]} downloads without the gate`);
    }
    assert.deepStrictEqual(found.sort(), ['hf-download', 'node-catalog-download', 'node-download-resume']);
    assert.match(handlerBody('node-catalog'), /modelSource/);
});

test('the Models screen has no download buttons when the source does not allow them', () => {
    const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
    const html = read('index.html');
    assert.match(html, /<script src="model-source.js"><\/script>[\s\S]*<script src="models-store.js"><\/script>/);
    const store = read('models-store.js');
    assert.match(store, /ModelSource\.allows\(r\.modelSource, want\)/);
    assert.match(store, /state\.mayDownload = allows\('catalogue'\);/);
    assert.match(store, /state\.maySearch = allows\('internet'\);/);
    const view = read('models-view.js');
    assert.match(view, /if \(!may\) return \[el\('span', 'model-off catalog-source-off', 'Set by your organisation'\)/);
    assert.match(view, /rule\.id = 'node-catalog-source-note';/);
});

test('which models may run here, and the rule in words (#616)', () => {
    const rule = (own_models) => ms.ownModels({ success: true, data: { own_models } });
    const [a, b] = ['a'.repeat(64), 'b'.repeat(64)];
    assert.ok(rule({ choice: 'any', models: [] }).allows(a));
    assert.strictEqual(rule({ choice: 'any', models: [] }).text, '');
    const listed = rule({ choice: 'listed', models: [{ name: 'One', sha256: a }] });
    assert.deepStrictEqual([listed.allows(a), listed.allows(b), listed.allows(undefined)], [true, false, false]);
    assert.match(listed.text, /these models on this computer: One\.$/);
    assert.match(rule({ choice: 'fixed', models: [{ name: 'One', sha256: a }] }).text, /one model on every computer: One\.$/);
    // The NODE's word for a rule that it can't read: nothing runs.
    const unknown = rule({ choice: 'unknown', models: [] });
    assert.strictEqual(unknown.allows(a), false);
    assert.match(unknown.text, /allows no models/);
});
