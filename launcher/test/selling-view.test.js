'use strict';
// "Can this computer be sold?" in the Launcher (#218).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { viewOf } = require('../selling-view');
const { pageSource } = require('./page-source');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

test('Windows and other technology limits grey selling out', () => {
    const v = viewOf({ success: true, data: { can_sell: false, supported: false, reasons: [
        { code: 'not_linux', message: 'gVisor runs only on Linux, and this computer runs Windows.', permanent: true },
    ] } });
    assert.strictEqual(v.state, 'greyed');
    assert.strictEqual(v.canTurnOn, false);
    assert.match(v.title, /can't be sold/);
    assert.deepStrictEqual(v.reasons, ['gVisor runs only on Linux, and this computer runs Windows.']);
    assert.strictEqual(v.showFixes, false);
});

test('a supported computer that is not ready yet says what to fix', () => {
    const v = viewOf({ success: true, data: { can_sell: false, supported: true, reasons: [
        { code: 'not_dedicated', message: 'Not marked as dedicated.', permanent: false },
        { code: 'gpu_not_tested', message: 'GPU X is not on the tested list.', permanent: false },
    ] } });
    assert.strictEqual(v.state, 'not-yet');
    assert.strictEqual(v.canTurnOn, false);
    assert.strictEqual(v.showFixes, true);
    assert.strictEqual(v.reasons.length, 2);
});

test('only can_sell and supported both true give Yes', () => {
    assert.strictEqual(viewOf({ success: true, data: { can_sell: true, supported: true, reasons: [] } }).state, 'yes');
    // Contradictory answers are treated as the safer one.
    assert.strictEqual(viewOf({ success: true, data: { can_sell: true, supported: false } }).state, 'greyed');
    assert.strictEqual(viewOf({ success: true, data: { can_sell: true, supported: true, reasons: [{ code: 'x', message: 'y' }] } }).state, 'not-yet');
});

test('no answer, an error or a malformed answer is greyed out, never Yes', () => {
    const cases = [
        undefined, null, {}, { success: false, error: 'connect ECONNREFUSED' },
        { success: true }, { success: true, data: null }, { success: true, data: 'yes' },
        { success: true, data: { can_sell: 'true', supported: true } },
        { success: true, data: { can_sell: true } },
        { success: true, data: { can_sell: true, supported: true, reasons: 'none' } },
        { success: false, status: 500, data: { can_sell: true, supported: true } },
    ];
    for (const c of cases) {
        const v = viewOf(c);
        assert.strictEqual(v.state, 'unknown', JSON.stringify(c));
        assert.strictEqual(v.canTurnOn, false);
        assert.match(v.title, /Can't check now/);
    }
});

test('reason messages are kept as plain strings for textContent', () => {
    const v = viewOf({ success: true, data: { can_sell: false, supported: true, reasons: [
        { code: 'x', message: '<script>alert(1)</script>' }, { code: 'y', message: 42 },
    ] } });
    assert.deepStrictEqual(v.reasons, ['<script>alert(1)</script>', '42']);
});

test('the panel is wired, read only, and uses textContent', () => {
    const pre = read('preload.js');
    const main = read('main.js');
    // The page is index.html (markup and script tags) plus page.js (its
    // script): the panel's code lives in page.js.
    const html = pageSource();
    assert.match(pre, /nodeSellingEligibility:\s*\(\)\s*=>\s*ipcRenderer\.invoke\('node-selling-eligibility'\)/);
    assert.match(main, /registerSafe\('node-selling-eligibility',\s*async \(\) =>/);
    assert.match(read('node-daemon.js'), /sellingEligibility\(\)\s*\{\s*return this\._r\('GET', '\/v1\/selling\/eligibility'[,)]/);
    const i = html.indexOf('function renderNodeSellingSection(');
    const j = html.indexOf('// ─── end of selling eligibility', i);
    assert.ok(i > 0 && j > i);
    const block = html.slice(i, j);
    assert.doesNotMatch(block, /innerHTML|insertAdjacentHTML|outerHTML|\son[a-z]+=/);
    assert.match(block, /SellingView\.viewOf\(/);
    // Nothing in the panel can turn selling on: the switch is always disabled
    // unless the daemon said yes, and even then selling isn't built yet (#205).
    assert.match(block, /disabled = true/);
    // The panel is part of the Marketplace view, and selling-view.js loads
    // before page.js, which uses SellingView.
    const m = html.indexOf('views.marketplace = function()');
    const mEnd = html.indexOf('\n        };', m);
    assert.ok(m > 0 && mEnd > m);
    assert.match(html.slice(m, mEnd), /const selling = renderNodeSellingSection\(\);[\s\S]*container\.appendChild\(selling\);/);
    const index = read('index.html');
    const sv = index.indexOf('<script src="selling-view.js"></script>');
    assert.ok(sv > 0 && sv < index.indexOf('<script src="page.js"></script>'));
    const pkg = JSON.parse(read('package.json'));
    assert.ok(pkg.build.files.includes('selling-view.js'));
});
