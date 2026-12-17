// The Demo tab and its demo-only IPC were removed. These checks keep them
// from coming back by accident: the page, the preload bridge and the main
// process must not mention the demo view or its three IPC channels.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { pageSource } = require('./page-source');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

test('the page has no Demo tab or demo view', () => {
    const page = pageSource();
    assert.doesNotMatch(page, /data-tab="demo"/);
    assert.doesNotMatch(page, /views\.demo\b/);
    assert.doesNotMatch(page, /refreshDemoTab|refreshDashboardDemoSummary|getDemoStatus/);
});

test('preload exposes no demo methods', () => {
    const preload = read('preload.js');
    for (const name of ['getDemoStatus', 'runPreDemoCheck', 'triggerFailover']) {
        assert.doesNotMatch(preload, new RegExp(`\\b${name}\\b`), name);
    }
});

test('main.js registers no demo handlers', () => {
    const main = read('main.js');
    for (const ch of ['get-demo-status', 'run-pre-demo-check', 'trigger-failover']) {
        assert.doesNotMatch(main, new RegExp(`['"]${ch}['"]`), ch);
    }
});
