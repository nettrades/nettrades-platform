// =============================================================================
// FILE: launcher/test/icon.test.js
// PURPOSE:
//   The Launcher has its own icon (#99): electron-builder makes those of
//   Windows and macOS from build-resources/icon.png, and shows Electron's own
//   without an error when the file is missing or too small.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const pkg = require('../package.json');

test('the icon is there, square, and large enough for every system', () => {
    const png = fs.readFileSync(path.join(__dirname, '..', pkg.build.directories.buildResources, 'icon.png'));
    assert.strictEqual(png.subarray(1, 4).toString(), 'PNG');
    const [width, height] = [png.readUInt32BE(16), png.readUInt32BE(20)];
    assert.strictEqual(width, height);
    assert.ok(width >= 512, `macOS needs 512, and it has ${width}`);
    assert.ok(pkg.build.files.includes('build-resources/icon.png'), 'the window uses it too');
});

test('Linux finds the entry of the menu that belongs to the window', () => {
    assert.strictEqual(pkg.desktopName, `${pkg.name}.desktop`);
    assert.strictEqual(pkg.build.linux.syncDesktopName, true);
});
