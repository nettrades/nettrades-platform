// =============================================================================
// FILE: launcher/test/hours-admin.test.js
// PURPOSE:
//   The organisation's working hours (hours-admin.js): what the form makes of
//   saved hours, and what is sent. The panel itself runs in
//   test-e2e/web-hours.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { now, open, send, usual } = require('../hours-admin');

const HOURS = {
    time_zone: 'Europe/London',
    week: { mon: [['08:00', '12:30'], ['13:30', '24:00']], fri: [['22:00', '06:00']] },
    closed: [{ first: '2026-12-24', last: '2027-01-02', name: 'Winter break' }],
    holidays: { country: 'GB', part: 'ENG' },
};

test('what is opened and sent again is the same, and the saved hours stay as they are', () => {
    const before = structuredClone(HOURS);
    const draft = open(HOURS);
    assert.deepEqual(draft.week.sun, []);
    assert.equal(draft.week.mon[1][1], '00:00', 'a time field has no 24:00');
    assert.deepEqual(send(draft), HOURS);
    draft.week.mon[0][0] = '09:00';
    assert.deepEqual(HOURS, before);
});

test('the first hours are those of an office, without holidays until somebody chooses them', () => {
    const sent = send(open(usual('Asia/Kolkata')));
    assert.deepEqual(Object.keys(sent.week), ['mon', 'tue', 'wed', 'thu', 'fri']);
    assert.equal(sent.time_zone, 'Asia/Kolkata');
    assert.ok(!('holidays' in sent));
});

test('a time or a closure that is not complete is not sent', () => {
    const draft = open(HOURS);
    draft.week.tue.push(['', '']);
    assert.throws(() => send(draft), /Tuesday: say from when until when/);
    draft.week.tue.pop();
    draft.closed.push({ first: '', last: '', name: 'Move' });
    assert.throws(() => send(draft), /needs its first day/);
    draft.closed[1].first = '2027-03-01';
    assert.deepEqual(send(draft).closed[1], { first: '2027-03-01', last: '2027-03-01', name: 'Move' });
});

test('a sentence says what is now, in the time zone of the organisation', () => {
    assert.match(now({ hours: null }), /starts at any time/);
    const said = now({ hours: { ...HOURS, time_zone: 'Asia/Tokyo' }, working_now: true, until: '2027-01-04T09:00:00+00:00' });
    assert.match(said, /^It is working time now\. That changes on .*6.*00.*\(Asia\/Tokyo\)\.$/);
    assert.equal(now({ hours: HOURS, working_now: true, until: null }), 'It is working time now.');
    assert.match(now({ hours: HOURS, working_now: false, until: null }), /may start\.$/);
});
