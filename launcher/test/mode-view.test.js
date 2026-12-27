'use strict';
// The operational mode in force, shown on the Node panel (#185).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { modeView } = require('../mode-view');

const health = (coordinator) => ({ success: true, data: { status: 'ok', coordinator } });

test('a NODE on its own is in 100% Sovereign AI, set on this computer', () => {
    const v = modeView(health({ enrolled: false, error: '', operational_mode: 'sovereign' }));
    assert.strictEqual(v.mode, 'sovereign');
    assert.strictEqual(v.label, '🔴 100% Sovereign AI');
    assert.strictEqual(v.setByOrganisation, false);
    assert.match(v.detail, /only this computer/);
});

test('an enrolled NODE shows its Coordinator\'s mode, set by the organisation', () => {
    for (const [mode, label] of [['sovereign', '🔴 100% Sovereign AI'], ['hybrid', '🟡 Hybrid Mode'], ['cloud', '🟢 Cloud']]) {
        const v = modeView(health({ enrolled: true, node_key: 'nd-0123456789abcdef', operational_mode: mode, mode_from_coordinator: mode }));
        assert.strictEqual(v.mode, mode);
        assert.strictEqual(v.label, label);
        assert.strictEqual(v.setByOrganisation, true);
        assert.match(v.detail, /Set by your organisation/);
    }
});

test('a looser mode that lapsed says why the NODE is in 100% Sovereign AI', () => {
    const v = modeView(health({ enrolled: true, operational_mode: 'sovereign', mode_from_coordinator: 'cloud' }));
    assert.strictEqual(v.mode, 'sovereign');
    assert.match(v.detail, /hasn't heard from its Coordinator/);
});

test('anything unclear is shown as 100% Sovereign AI, never looser', () => {
    for (const r of [undefined, null, { success: false }, { success: true }, { success: true, data: {} },
        health(undefined), health({ enrolled: true, operational_mode: 'turbo' }), health({ enrolled: true })]) {
        const v = modeView(r);
        assert.strictEqual(v.mode, 'sovereign', JSON.stringify(r));
        assert.strictEqual(v.label, '🔴 100% Sovereign AI');
    }
});

test('the page shows the mode and the build ships the file', () => {
    const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
    assert.match(read('index.html'), /<script src="mode-view.js"><\/script>/);
    assert.match(require('./page-source').pageSource(), /ModeSwitch\.fromNode\(PolicyView\.policyView\(/);
    assert.ok(JSON.parse(read('package.json')).build.files.includes('mode-view.js'));
});
