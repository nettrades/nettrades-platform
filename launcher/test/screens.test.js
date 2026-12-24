// =============================================================================
// FILE: launcher/test/screens.test.js
// PURPOSE:
//   Runs the screen tests (test-e2e/): each opens the real Launcher page in
//   Electron and looks at what it shows. The list comes from package.json:
//   every script "test:<name>" that starts Electron. So a new screen test
//   runs here, and on CI, as soon as it has its script.
//
//   They run on a virtual display (xvfb-run), so no window opens on the
//   screen of the person running the tests. CI has one and must run them:
//   there, a missing display is a failure, not a skipped test.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { spawn, spawnSync } = require('node:child_process');

const ROOT = path.join(__dirname, '..');
const scripts = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8')).scripts;
const screens = Object.entries(scripts)
    .map(([name, command]) => [name, /^electron (test-e2e\/[\w-]+\.js)$/.exec(command)])
    .filter(([name, m]) => name.startsWith('test:') && m)
    .map(([name, m]) => ({ name, file: m[1] }));

const hasVirtualDisplay = process.platform === 'linux'
    && spawnSync('xvfb-run', ['--help'], { stdio: 'ignore' }).status === 0;
const skip = hasVirtualDisplay || process.env.CI
    ? false
    : 'no xvfb-run here; run one on your own screen with: npm run test:<name>';

// Each screen gets a display of its own, with numbers far enough apart that
// two starting at the same time never try the same one.
function run(file, display) {
    return new Promise((resolve) => {
        const child = spawn('xvfb-run', ['-a', '-n', String(display), require('electron'), '--no-sandbox', '--ozone-platform=x11', '--disable-gpu', file],
            { cwd: ROOT, timeout: 120_000 });
        let out = '';
        let err = '';
        child.stdout.on('data', (d) => { out += d; });
        child.stderr.on('data', (d) => { err += d; });
        child.on('error', (e) => resolve({ status: null, out, err: `${err}${e.message}` }));
        child.on('close', (status) => resolve({ status, out, err }));
    });
}

test('every screen test has its script', () => {
    const files = fs.readdirSync(path.join(ROOT, 'test-e2e'))
        .filter((f) => /\bopen\(/.test(fs.readFileSync(path.join(ROOT, 'test-e2e', f), 'utf8')) && f !== 'screen.js')
        .map((f) => `test-e2e/${f}`);
    assert.ok(files.length >= 5, files.join());
    assert.deepStrictEqual(screens.map((s) => s.file).sort(), files.sort());
});

test('the screens', { concurrency: 2, skip }, async (t) => {
    assert.ok(hasVirtualDisplay, 'CI needs xvfb-run for this test');
    await Promise.all(screens.map(({ name, file }, i) => t.test(name, async () => {
        const { status, out, err } = await run(file, 200 + 20 * i);
        assert.strictEqual(status, 0, `${out}\n${err}`);
    })));
});
