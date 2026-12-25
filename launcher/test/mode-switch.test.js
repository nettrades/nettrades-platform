// =============================================================================
// FILE: launcher/test/mode-switch.test.js
// PURPOSE:
//   The three operational modes as buttons (mode-switch.js): what each one
//   says, which can be pressed, and what an administrator reads before a
//   looser mode. How the panel looks and works is tested on the real pages:
//   test-e2e/mode-switch.js (the Launcher) and test-e2e/web-pages.js (the
//   admin console).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { MODES, fromCoordinator, fromNode, question } = require('../mode-switch');
const { policyView } = require('../policy-view');

const NOTHING = { marketplace: [], external: [] };
const coordinator = (over = {}) => fromCoordinator({
    success: true,
    data: { mode: 'sovereign', name: '100% Sovereign AI', changed_by_name: '', changed_at: null, connected: NOTHING, ...over },
});
const node = (over = {}) => fromNode(policyView({
    success: true,
    data: { operational_mode: 'sovereign', enrolled: false, mode_lapsed: false, api_formats: {}, local: {}, ...over },
}));
const enrolled = (organisation, local, inForce) => node({
    enrolled: true, operational_mode: inForce, local: local ? { operational_mode: local } : {},
    organisation: { operational_mode: organisation, api_formats: {} },
});
const states = (v) => v.modes.map((m) => [m.value, m.pressed, m.locked]);
const text = (q) => [q.title, ...q.lines].join('\n');

test('the documented modes and names, the strictest first', () => {
    assert.deepStrictEqual(MODES.map((m) => `${m.value} ${m.icon} ${m.name}`), [
        'sovereign 🔴 100% Sovereign AI', 'hybrid 🟡 Hybrid Mode', 'cloud 🟢 Cloud',
    ]);
});

test("the organisation's mode: which is in force, and who chose it when", () => {
    const v = coordinator({ mode: 'hybrid', changed_by_name: 'Ada L.', changed_at: '2026-12-24T12:00:00+00:00' });
    assert.strictEqual(v.ok, true);
    assert.strictEqual(v.scope, 'organisation');
    assert.strictEqual(v.mode, 'hybrid');
    assert.deepStrictEqual(states(v), [['sovereign', false, false], ['hybrid', true, false], ['cloud', false, false]]);
    assert.match(v.detail, /^Chosen by Ada L\. on .*2026/);
    // Nobody has chosen one yet (the time is that of the installation), or
    // only the service key is known.
    const at = { changed_at: '2026-12-24T12:00:00+00:00' };
    assert.strictEqual(coordinator({ ...at, changed_by: '' }).detail, 'A new installation starts in this mode.');
    assert.match(coordinator({ ...at, changed_by: 'service' }).detail, /^Chosen on .*2026/);
});

test('what can not be read is never shown as a mode', () => {
    for (const r of [null, { success: false, error: 'It is off.' }, { success: true, data: {} }, { success: true, data: { mode: 'turbo' } }]) {
        const v = fromCoordinator(r);
        assert.strictEqual(v.ok, false, JSON.stringify(r));
        assert.ok(v.error, JSON.stringify(r));
        assert.deepStrictEqual(v.modes, []);
    }
    assert.strictEqual(fromCoordinator({ success: false, error: 'It is off.' }).error, 'It is off.');
    assert.strictEqual(fromNode(policyView(null)).ok, false);
});

test('a computer on its own chooses freely', () => {
    const v = node({ operational_mode: 'cloud', local: { operational_mode: 'cloud' } });
    assert.strictEqual(v.scope, 'computer');
    assert.deepStrictEqual(states(v), [['sovereign', false, false], ['hybrid', false, false], ['cloud', true, false]]);
});

test("a computer of an organisation: stricter is possible, looser is not", () => {
    const v = enrolled('hybrid', '', 'hybrid');
    assert.deepStrictEqual(states(v), [['sovereign', false, false], ['hybrid', true, false], ['cloud', false, true]]);
    assert.match(v.modes[2].note, /Set by your organisation/);
    // The organisation's own mode means "follow the organisation": the limit
    // on this computer goes away instead of staying at today's mode.
    assert.strictEqual(v.modes[0].send, 'sovereign');
    assert.strictEqual(v.modes[1].send, null);
    assert.strictEqual(enrolled('hybrid', 'sovereign', 'sovereign').modes[1].send, null);
});

test('no question on the way to a stricter mode, or for the one in force', () => {
    const v = coordinator({ mode: 'cloud' });
    for (const mode of ['sovereign', 'hybrid', 'cloud']) assert.strictEqual(question(v, mode), null, mode);
});

test('before a looser mode: what may leave, where to, and for whom', () => {
    const q = question(coordinator(), 'hybrid');
    assert.strictEqual(q.title, 'Switch to Hybrid Mode?');
    assert.match(text(q), /can leave your organisation/);
    assert.match(text(q), /GPU marketplace/);
    assert.doesNotMatch(text(q), /outside AI services/);
    assert.match(text(q), /everyone in your organisation/);
    assert.strictEqual(q.yes, 'Switch to Hybrid Mode');
    assert.strictEqual(q.no, 'Keep 100% Sovereign AI');

    const c = question(coordinator({ mode: 'hybrid' }), 'cloud');
    assert.match(text(c), /GPU marketplace/);
    assert.match(text(c), /outside AI services/);
    assert.strictEqual(c.no, 'Keep Hybrid Mode');

    const own = question(node(), 'cloud');
    assert.match(text(own), /can leave this computer/);
    assert.doesNotMatch(text(own), /organisation/);
});

test('the question says what is connected now', () => {
    const none = /Nothing outside is connected yet/;
    assert.match(text(question(coordinator(), 'cloud')), none);
    assert.match(text(question(node(), 'hybrid')), none);
    const external = { marketplace: [], external: ['api.example.com', 'Example AI'] };
    // Hybrid Mode doesn't allow the outside AI services, so they don't count.
    assert.match(text(question(coordinator({ connected: external }), 'hybrid')), none);
    const q = text(question(coordinator({ connected: external }), 'cloud'));
    assert.match(q, /Connected now: api\.example\.com, Example AI\./);
    assert.doesNotMatch(q, none);
    // An answer that doesn't say what is connected: then the question doesn't
    // claim that nothing is.
    const unknown = text(question(coordinator({ connected: undefined }), 'cloud'));
    assert.doesNotMatch(unknown, none);
    assert.match(unknown, /didn't say what is connected/);
});

test('a mode that does not exist, or is locked, can not be asked about', () => {
    assert.throws(() => question(coordinator(), 'turbo'));
    assert.throws(() => question(enrolled('hybrid', '', 'hybrid'), 'cloud'));
});
