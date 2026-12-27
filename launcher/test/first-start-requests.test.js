// The first start of the Launcher needs no other program on the computer, and
// contacts nothing outside it.
// The check itself is test-e2e/first-start-requests.js, which starts the real
// Launcher with an empty profile behind a proxy that records every host.
// electron.js says when it is skipped.
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { spawnSync } = require('node:child_process');
const { ROOT, skip, electronProgram } = require('./electron');

test('a first start needs no other program and contacts nothing outside this computer', { skip }, () => {
    electronProgram(); // downloaded, before the script starts it
    const run = spawnSync('xvfb-run', ['-a', process.execPath, 'test-e2e/first-start-requests.js'], {
        cwd: ROOT, encoding: 'utf8', timeout: 180_000, env: { ...process.env, NT_WATCH_SECONDS: '12' },
    });
    assert.strictEqual(run.status, 0, `${run.stdout}\n${run.stderr}`);
    const summary = JSON.parse(run.stdout);
    assert.strictEqual(summary.started, true);
    assert.strictEqual(summary.spelling, true);
    assert.deepStrictEqual(summary.contacted, {});
});
