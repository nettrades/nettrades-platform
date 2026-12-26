// =============================================================================
// FILE: launcher/test/usage-view.test.js
// PURPOSE:
//   How much the models are used (usage-view.js): the bars of the chart and its
//   scale. The panel itself runs in test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { bars, outcome, top } = require('../usage-view');

const data = (days, found) => ({ days, today: '2026-03-02', by_day: found });

test('a bar for each day, also without a request', () => {
    const all = bars(data(7, [{ day: '2026-02-28', requests: 5, failed: 1 }, { day: '2026-03-02', requests: 2, failed: 0 }]));
    assert.deepEqual(all.map((b) => b.requests), [0, 0, 0, 0, 5, 0, 2]);
    assert.equal(all[4].failed, 1);
    assert.match(all[4].name, /28/);
});

test('a long time is shown by the month', () => {
    const all = bars(data(365, [{ day: '2026-02-01', requests: 5, failed: 1 }, { day: '2026-02-28', requests: 2, failed: 1 }, { day: '2025-03-03', requests: 9, failed: 0 }]));
    assert.equal(all.length, 13);
    assert.deepEqual([all[0].requests, all[11], all[12].requests], [9, { name: all[11].name, requests: 7, failed: 2 }, 0]);
});

test('the scale ends at a round number', () => {
    assert.deepEqual([0, 1, 3, 10, 11, 480, 501, 1300000].map(top), [1, 1, 5, 10, 20, 500, 1000, 2000000]);
});

test('what became of a request is said in words', () => {
    for (const status of ['ok', 'interrupted', 'engine_error', 'no_placement']) assert.notEqual(outcome({ status }), status);
});
