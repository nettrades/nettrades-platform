// =============================================================================
// FILE: launcher/test/keys-admin.test.js
// PURPOSE:
//   The API keys (keys-admin.js): how long one can last, and what a key says
//   about itself. The panels themselves run in test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { facts, lengths, uses } = require('../keys-admin');

const NOW = Date.parse('2026-12-26T12:00:00Z');
const key = (more) => ({
    scopes: ['inference', 'models:read'], workspace_name: 'Default', workspace_archived: false, revoked: false, expires_at: null,
    last_used_at: null, total_requests: 0, quota_per_minute: null, quota_per_day: null, ...more,
});

test('a key lasts no longer than the administrator allows', () => {
    const days = (max) => lengths(max).map(([d]) => d);
    assert.deepEqual(days(365), [7, 30, 90, 365]);
    assert.deepEqual(days(60), [7, 30, 60]);
    assert.deepEqual(days(3), [3]);
    // Only without a limit can it be without an end.
    assert.deepEqual(days(0), [7, 30, 90, 365, 0]);
});

test('what a key is for is said in words', () => {
    assert.equal(uses(['inference', 'models:read', 'agents']), 'Use the AI models, Run agents');
    assert.equal(uses(['mcp', 'documents:read']), 'Connect an AI program (MCP)');
    assert.equal(uses(['review']), 'review');
});

test('a key says how long it lasts, and stands out before its end', () => {
    const at = (time) => facts(key({ expires_at: time }), NOW);
    assert.deepEqual([facts(key(), NOW).soon, at('2027-03-01T00:00:00Z').soon, at('2026-12-01T00:00:00Z').soon], [false, false, false]);
    assert.ok(facts(key(), NOW).text.endsWith('no end · never used'));
    assert.ok(at('2026-12-27T11:00:00Z').soon && at('2026-12-27T11:00:00Z').text.includes('ends in 1 day ·'));
    assert.ok(at('2027-01-05T12:00:00Z').text.includes('ends in 10 days'));
    assert.ok(at('2026-12-01T00:00:00Z').text.includes('ended on '));
});

test('its use, its limits and why it does not work', () => {
    const one = facts(key({ last_used_at: '2026-12-25T10:00:00Z', total_requests: 1, quota_per_minute: 60, quota_per_day: 5000, workspace_archived: true }), NOW).text;
    assert.match(one, /last used on .*, 1 request · at most 60 a minute and 5.000 a day · stopped while the workspace is archived$/);
    assert.match(facts(key({ visitor_per_minute: 5, visitor_per_day: 50 }), NOW).text, / · for each visitor at most 5 a minute and 50 a day$/);
    const off = facts(key({ revoked: true, revoked_at: '2026-12-20T00:00:00Z', revoked_by_name: 'Ada', revoked_reason: 'lost laptop', expires_at: '2026-12-28T00:00:00Z' }), NOW);
    assert.ok(/revoked on .* by Ada: lost laptop/.test(off.text) && !off.soon);
});
