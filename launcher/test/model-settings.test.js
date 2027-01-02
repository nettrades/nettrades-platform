// The lists of a model's settings (#296). The form itself is tested in the
// real page, test-e2e/models.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { contexts, temperatures, toSend } = require('../model-settings');

const values = (choices) => choices.map(([value]) => value);

test('the context lengths end with the model\'s own', () => {
    assert.deepStrictEqual(values(contexts({ min: 4096, max: 32768 }, null)), ['', '4096', '8192', '16384', '32768']);
    assert.deepStrictEqual(values(contexts({ min: 4096, max: 40960 }, null)), ['', '4096', '8192', '16384', '32768', '40960']);
    // A model that can't see more than 2,048 tokens has one length.
    assert.deepStrictEqual(values(contexts({ min: 2048, max: 2048 }, null)), ['', '2048']);
    assert.deepStrictEqual(contexts({ min: 4096, max: 8192 }, null)[1], ['4096', '4,096 tokens, about 3,000 words']);
});

test('a value that another program saved is shown, and not replaced', () => {
    assert.ok(values(contexts({ min: 4096, max: 32768 }, 10000)).includes('10000'));
    assert.ok(values(temperatures(0.55)).includes('0.55'));
    assert.strictEqual(temperatures(0.7).length, temperatures(null).length);
});

test('automatic is sent as nothing, and a temperature of 0 as 0', () => {
    assert.deepStrictEqual(toSend({ context: '', card: '', temperature: '' }), { context_length: null, graphics_card: '', temperature: null });
    assert.deepStrictEqual(toSend({ context: '8192', card: 'off', temperature: '0' }), { context_length: 8192, graphics_card: 'off', temperature: 0 });
});
