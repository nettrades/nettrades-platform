// What the Launcher on Windows tells the NODE about keyboard and mouse (#173).
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const Module = require('node:module');

// main/idle.js needs Electron and the NODE's program, which aren't here.
const load = Module._load;
Module._load = function (name, ...more) { return name === 'electron' || name === './node' ? {} : load.call(this, name, ...more); };
const { toReport } = require('../main/idle');
Module._load = load;

test('nothing is sent while somebody works, and at once when they are back', () => {
    const state = { still: false, at: -Infinity };
    const sent = [];
    // [seconds since the last touch, the time in ms], one look every two seconds
    for (const [idle, now] of [[0, 0], [30, 2000], [59, 4000], [61, 6000], [63, 8000], [69, 14000], [71, 16000], [1, 18000], [3, 20000], [60, 77000]]) {
        const seconds = toReport(state, idle, now);
        if (seconds !== null) sent.push([seconds, now]);
    }
    assert.deepStrictEqual(sent, [[61, 6000], [71, 16000], [1, 18000], [60, 77000]]);
});
