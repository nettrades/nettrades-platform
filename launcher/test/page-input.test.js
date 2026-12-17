// =============================================================================
// FILE: launcher/test/page-input.test.js
// PURPOSE:
//   The Launcher page only displays data; files and dialogs are chosen in the
//   main process. These tests check that:
//     - main.js has no IPC handler that copies a file from a path the page
//       sends (models are added with 'upload-model', which opens the
//       main-process file picker), and no handler that passes page-supplied
//       options straight to a native dialog;
//     - every ${...} value written into innerHTML in the page (index.html and
//       page.js) goes through
//       escapeHtml(), apart from a short allow-list of constant values.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

test('no IPC handler takes a file path or dialog options from the page', () => {
    const main = read('main.js');
    const preload = read('preload.js');
    // 'import-model' copied whatever path the page sent; 'show-dialog'
    // passed the page's options to dialog.showMessageBox unchecked.
    for (const channel of ['import-model', 'show-dialog']) {
        assert.ok(!main.includes(`registerSafe('${channel}'`), `main.js still registers ${channel}`);
        assert.ok(!preload.includes(`'${channel}'`), `preload.js still invokes ${channel}`);
    }
    assert.ok(!preload.includes('importModel'), 'preload.js still exposes importModel');
    // Models are still added through the main-process file picker.
    assert.ok(main.includes("registerSafe('upload-model'"), 'upload-model must remain');
});

// Values that are constants defined in index.html itself, never data from
// the daemon, the Coordinator or the user.
const CONSTANT_VALUES = new Set(['info.icon', 'info.color']);

test('every value written into innerHTML in the page is escaped', () => {
    const unescaped = [];
    for (const file of require('./page-source').PAGE_FILES) read(file).split('\n').forEach((line, i) => {
        // Single-line template literals assigned to innerHTML (= or +=).
        const m = line.match(/innerHTML\s*\+?=\s*`(.*)`/);
        if (!m) return;
        for (const expr of m[1].matchAll(/\$\{([^}]*)\}/g)) {
            const e = expr[1].trim();
            if (e.startsWith('escapeHtml(') || CONSTANT_VALUES.has(e)) continue;
            unescaped.push(`${file}:${i + 1}: \${${e}}`);
        }
    });
    assert.deepStrictEqual(unescaped, []);
});
