// The first start of the Launcher contacts nothing outside this computer.
// The check itself is test-e2e/first-start-requests.js, which starts the real
// Launcher with an empty profile behind a proxy that records every host.
//
// It runs on a virtual display (xvfb-run), so it never opens a window on the
// screen of the person running the tests. CI has one and must run it: there,
// a missing display is a failure, not a skipped test.
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { spawnSync } = require('node:child_process');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const hasVirtualDisplay = process.platform === 'linux'
    && spawnSync('xvfb-run', ['--help'], { stdio: 'ignore' }).status === 0;
const skip = hasVirtualDisplay || process.env.CI
    ? false
    : 'no xvfb-run here; run it on your own screen with: npm run test:first-start';

test('a first start contacts nothing outside this computer', { skip }, () => {
    assert.ok(hasVirtualDisplay, 'CI needs xvfb-run for this test');
    const run = spawnSync('xvfb-run', ['-a', process.execPath, 'test-e2e/first-start-requests.js'], {
        cwd: ROOT, encoding: 'utf8', timeout: 180_000, env: { ...process.env, NT_WATCH_SECONDS: '12' },
    });
    assert.strictEqual(run.status, 0, `${run.stdout}\n${run.stderr}`);
    // On a new checkout, Electron first prints that it downloads itself.
    const summary = JSON.parse(run.stdout.slice(run.stdout.indexOf('{')));
    assert.strictEqual(summary.started, true);
    assert.deepStrictEqual(summary.contacted, {});
});
