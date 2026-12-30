// The models that a computer gets from its Coordinator (coordinator-models.js,
// #617): part of the catalogue, and asked for by their checksum.
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { join, offerOf, usable } = require('../coordinator-models');
const sites = require('../download-sites');
const { NodeClient } = require('../node-daemon');
const main = require('./page-source').mainSource();

const [A, B] = ['a'.repeat(64), 'b'.repeat(64)];
const HF = { id: 'huggingface', label: 'Hugging Face' };
const ONE = { id: 'one', name: 'One', filename: 'one.gguf', sha256: A, sources: [HF] };
const offer = (sha256, more) => ({ sha256, filename: 'x.gguf', name: 'X', quant: 'Q4', licence: 'MIT', size_bytes: 5, ...more });

test('a model of our catalogue gets one more place, the first one', () => {
    const [one, two] = join([ONE, { ...ONE, id: 'two', sha256: null }], [offer(A)], false);
    assert.deepStrictEqual(one.sources.map((s) => s.id), ['coordinator', 'huggingface']);
    assert.strictEqual(one.atCoordinator, true);
    assert.deepStrictEqual([two.sources, two.atCoordinator], [[HF], undefined]);
    assert.deepStrictEqual(join([ONE], [offer(A)], true)[0].sources.map((s) => s.id), ['coordinator']);
    assert.deepStrictEqual(join([ONE], [], true), [ONE]);
});

test('any other model of the Coordinator is an entry of its own', () => {
    const [, more] = join([ONE], [offer(B, { name: 'House' })], false);
    assert.strictEqual(more.id, `coordinator:${B}`);
    assert.deepStrictEqual([more.name, more.sha256, more.approx_size_bytes, more.sources.map((s) => s.id)], ['House', B, 5, ['coordinator']]);
    assert.strictEqual(more.recommended, false);
});

test('an answer that has not what is needed is left out', () => {
    assert.deepStrictEqual(usable({ models: [offer(A), offer('A'.repeat(64)), offer(B, { filename: 5 }), offer(B, { size_bytes: 0 }), null] }), [offer(A)]);
    for (const odd of [null, {}, { models: 'x' }]) assert.deepStrictEqual(usable(odd), []);
});

test('it is asked for by the checksum of what the page shows', () => {
    const offers = [offer(A), offer(B)];
    assert.strictEqual(offerOf(offers, 'one', ONE).sha256, A);
    assert.strictEqual(offerOf(offers, `coordinator:${B}`, null).sha256, B);
    for (const odd of [B, `coordinator:${'c'.repeat(64)}`, '', null, {}]) assert.strictEqual(offerOf(offers, odd, null), null);
    assert.strictEqual(offerOf(offers, 'three', { sha256: null }), null);
});

test('the Coordinator has a name for people, and comes before the site they prefer', () => {
    assert.strictEqual(sites.siteLabel(sites.siteOf('coordinator')), 'your Coordinator');
    const list = [{ id: 'coordinator' }, HF, { id: 'modelscope' }];
    assert.deepStrictEqual(sites.orderSources(list, 'modelscope').map((s) => s.id), ['coordinator', 'modelscope', 'huggingface']);
    assert.strictEqual(sites.validPrefs({ preferred: 'coordinator', autoFallback: false }), false);
});

test('only the checksum and the name go to the NODE, never an address', () => {
    const from = main.slice(main.indexOf('async function fromCoordinator('), main.indexOf('// Model catalogue → Node download.'));
    assert.match(from, /c\.coordinatorDownload\(ours \? ours\.filename : offer\.filename, offer\.sha256\)/);
    assert.doesNotMatch(from, /url/i);
    assert.match(main, /if \(!known\.data\.coordinator_only\) \{/);
});

test('the NODE is asked with its own two requests', async () => {
    const asked = [];
    const client = Object.create(NodeClient.prototype);
    client._r = (...args) => { asked.push(args); return Promise.resolve({}); };
    await client.coordinatorModels();
    await client.coordinatorDownload('x.gguf', A);
    assert.deepStrictEqual(asked, [['GET', '/v1/models/coordinator'], ['POST', '/v1/models/download', { coordinator: true, filename: 'x.gguf', sha256: A }]]);
});
