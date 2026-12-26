// =============================================================================
// FILE: launcher/test/electron.js
// PURPOSE:
//   What the tests that start Electron share (screens.test.js and
//   first-start-requests.test.js).
//
//   They run on a virtual display (xvfb-run), so no window opens on the
//   screen of the person running the tests. Without one they are skipped,
//   except on CI: it has one and must run them, so there a missing display is
//   a failure, not a skipped test.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const assert = require('node:assert');
const { spawnSync } = require('node:child_process');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const hasVirtualDisplay = process.platform === 'linux'
    && spawnSync('xvfb-run', ['--help'], { stdio: 'ignore' }).status === 0;
const skip = hasVirtualDisplay || process.env.CI
    ? false
    : 'no xvfb-run here; run it on your own screen with its script in package.json (npm run test:<name>)';

/**
 * The Electron program. On a new checkout it downloads itself when it is
 * first asked for. The test files run at the same time, and two downloads
 * would write over each other, so this lets one in at a time (flock ends its
 * lock with the process, also when that is killed).
 */
function electronProgram() {
    assert.ok(hasVirtualDisplay, 'CI needs xvfb-run for this test');
    const r = spawnSync('flock', [path.join(ROOT, 'node_modules', 'electron'), process.execPath, '-p', "require('electron')"],
        { cwd: ROOT, encoding: 'utf8', timeout: 300_000 });
    assert.strictEqual(r.status, 0, `Electron is not installed: ${r.stderr || r.error}`);
    // What every package has, and a new checkout doesn't yet.
    const words = spawnSync('flock', [path.join(ROOT, 'node_modules', 'electron'), process.execPath, path.join(ROOT, 'build-scripts', 'fetch-dictionaries.js')],
        { cwd: ROOT, encoding: 'utf8', timeout: 300_000 });
    assert.strictEqual(words.status, 0, `The spelling dictionaries are not here: ${words.stderr || words.error}`);
    return r.stdout.trim().split('\n').pop(); // before it, on a new checkout: that it downloads itself
}

module.exports = { ROOT, skip, electronProgram };
