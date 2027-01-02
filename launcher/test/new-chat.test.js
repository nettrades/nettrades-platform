'use strict';
// Where a new chat begins on a computer without a graphics card (#938).
const test = require('node:test');
const assert = require('node:assert');
const { begins, why } = require('../new-chat');

const org = (more) => ({ success: true, signedIn: true, ...more });
const list = (more) => ({ processorOnly: true, newChatsHere: false, org: org(), ...more });
const MENU = ['node:a', 'org:', 'org:big', 'coordinator'];

test('without a graphics card a new chat begins with the model of the organisation', () => {
    assert.strictEqual(begins(MENU, list(), true), 'org:');
    assert.strictEqual(begins(['node:a', 'org:big'], list(), true), 'org:big', 'it has no default');
    assert.match(why('org:', list(), true), /no graphics card/);
});

test('everything else stays as it was', () => {
    assert.strictEqual(begins(MENU, list(), false), '', 'the person writes, or chose a model');
    assert.strictEqual(begins(MENU, list({ processorOnly: false }), true), '', 'there is a graphics card');
    assert.strictEqual(begins(MENU, list({ newChatsHere: true }), true), '', 'the person stays on this computer');
    assert.strictEqual(begins(['node:a'], list({ org: { success: false } }), true), '', 'no organisation');
    assert.strictEqual(begins(['node:a', 'coordinator'], list(), true), '', 'it has agents and no model');
    assert.strictEqual(why('org:', list({ processorOnly: false }), true), '');
    assert.strictEqual(why('node:a', null, true), '', 'the list is still on its way');
});

test('somebody who is signed in hears that the organisation can\'t be reached', () => {
    assert.match(why('node:a', list({ org: { success: false, signedIn: true } }), true), /can't be reached now/);
    assert.strictEqual(why('node:a', list({ org: { success: false } }), true), '', 'nobody signed in');
    assert.strictEqual(why('node:a', list({ newChatsHere: true, org: { success: false, signedIn: true } }), true), '');
});
