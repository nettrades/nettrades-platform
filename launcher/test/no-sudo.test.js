// =============================================================================
// FILE: launcher/test/no-sudo.test.js
// PURPOSE:
//   The Launcher runs nothing as an administrator (#191, #626). What needs one
//   is done by the installer, which asks in a terminal of its own, or by the
//   Coordinator's programs on the server.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { mainSource } = require('./page-source');

test('the main process never starts sudo, nor another program for it', () => {
    const src = mainSource();
    assert.ok(src.length > 50_000, 'the whole main process is read');
    for (const program of ['sudo', 'pkexec', 'doas', 'su', 'runas', 'osascript']) {
        assert.ok(!new RegExp(`(execFile|exec|spawn|spawnSync|execFileSync)\\(\\s*['"\`]${program}\\b`).test(src), program);
        assert.ok(!src.includes(`'${program}'`), program);
    }
    // Windows has no sudo: WSL and Ubuntu are installed with its own question.
    assert.match(src, /for \(const \[name, words\] of \[\['install-wsl', '--install --no-distribution'\], \['install-ubuntu', '--install -d Ubuntu-24\.04'\]\]\)/);
});

test('no script for administrators is shipped with it', () => {
    const { files } = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8')).build;
    assert.ok(!files.some((name) => /privileged|\.sh$/.test(name)));
});
