'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { makeChangeLogger } = require('../log-throttle');

function rec() {
    const lines = [];
    return { lines, log: makeChangeLogger({ logError: (m) => lines.push(['E', m]), logInfo: (m) => lines.push(['I', m]) }) };
}

test('the same failure is logged once', () => {
    const { lines, log } = rec();
    for (let i = 0; i < 10; i++) log.fail('fetchHealthNodes', 'fetch failed');
    assert.strictEqual(lines.length, 1);
    assert.match(lines[0][1], /^fetchHealthNodes failed: fetch failed/);
});

test('a different message is logged again', () => {
    const { lines, log } = rec();
    log.fail('k', 'fetch failed');
    log.fail('k', 'The operation was aborted due to timeout');
    log.fail('k', 'The operation was aborted due to timeout');
    assert.strictEqual(lines.length, 2);
});

test('recovery is logged once, and a later failure is logged again', () => {
    const { lines, log } = rec();
    log.ok('k'); // never failed: nothing
    log.fail('k', 'x');
    log.ok('k'); log.ok('k');
    log.fail('k', 'x');
    assert.deepStrictEqual(lines.map((l) => l[0]), ['E', 'I', 'E']);
    assert.strictEqual(lines[1][1], 'k recovered');
});

test('keys are independent', () => {
    const { lines, log } = rec();
    log.fail('a', 'x'); log.fail('b', 'x'); log.fail('a', 'x');
    assert.strictEqual(lines.length, 2);
});
