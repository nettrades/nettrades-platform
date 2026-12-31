// =============================================================================
// FILE: launcher/test/node-path.test.js
// PURPOSE:
//   The Launcher on a computer without a Coordinator (#7). What serves the
//   person's own chat, models, keys and updates needs no copy of the
//   platform: none of it reads a Coordinator's folder, its Compose file or its
//   .env, not even through a file that it uses.
//
//   Also: every part of the Launcher stays small enough to read in one go.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { ROOT, read, MAIN_FILES, PAGE_FILES } = require('./page-source');

// Where a Coordinator on this computer, or its administration, is the subject.
// Everything else in main/ is for every computer.
const COORDINATOR = ['backups', 'connected-tools', 'containers', 'coordinator-host', 'coordinator', 'coordinator-chat', 'deploy', 'docker-models', 'join-tokens', 'sign-in'].map((name) => `main/${name}.js`);
const NODE = MAIN_FILES.filter((f) => f.startsWith('main/') && !COORDINATOR.includes(f));

/** What a file uses, through every file of the Launcher that it requires: Map of name -> how it is reached. */
function reached(file, way = [file], found = new Map()) {
    if (found.has(file)) return found;
    found.set(file, way.join(' -> '));
    for (const [, name] of read(file).matchAll(/require\('(\.\.?\/[^']+)'\)/g)) {
        const next = path.relative(ROOT, require.resolve(path.join(ROOT, path.dirname(file), name))).split(path.sep).join('/');
        if (next.endsWith('.js')) reached(next, [...way, next], found);
    }
    return found;
}

test('the lists name every file of the main process', () => {
    for (const file of COORDINATOR) assert.ok(MAIN_FILES.includes(file), `${file} is gone: take it off the list`);
    for (const name of ['node', 'node-chat', 'node-models', 'node-rules', 'node-settings', 'model-search']) assert.ok(NODE.includes(`main/${name}.js`), name);
});

test('chat, models, keys and settings of this computer read nothing of a Coordinator', () => {
    // updates.js asks whether an installation runs, and nothing else.
    const allowed = { 'main/updates.js': /const \{ deployRunning \} = require\('\.\/deploy'\);/ };
    for (const file of NODE) {
        if (allowed[file]) { assert.match(read(file), allowed[file]); continue; }
        for (const [used, way] of reached(file)) {
            assert.ok(!COORDINATOR.includes(used), way);
            const code = read(used).replace(/^\s*(\/\/|\*|\/\*).*$/gm, '');
            assert.doesNotMatch(code, /PROJECT_ROOT|COMPOSE_FILE|ENV_FILE|docker-compose|(['"`/])\.env\b/, way);
        }
    }
});

test('a Coordinator’s .env is read in one file', () => {
    const readers = MAIN_FILES.filter((f) => /['"`/]\.env['"`]/.test(read(f)));
    assert.deepStrictEqual(readers, ['main/coordinator-host.js']);
});

test('no two files of the main process need each other', () => {
    // In a circle, the one that is loaded first sees nothing of the other.
    const follow = (file, way) => {
        assert.ok(!way.includes(file), [...way, file].join(' -> '));
        for (const [, name] of read(file).matchAll(/^const .* = require\('(\.\.?\/[^']+)'\);/gm)) {
            follow(path.relative(ROOT, require.resolve(path.join(ROOT, path.dirname(file), name))).split(path.sep).join('/'), [...way, file]);
        }
    };
    follow('main.js', []);
});

test('no file of the Launcher is long', () => {
    // The longest is about 630 lines today. A file that would pass the limit
    // is split by subject; the limit is not raised.
    const styles = fs.readdirSync(path.join(ROOT, 'styles')).map((f) => `styles/${f}`);
    const own = [...new Set([...MAIN_FILES, ...PAGE_FILES, ...styles, 'preload.js', ...fs.readdirSync(ROOT).filter((f) => f.endsWith('.js'))])];
    assert.ok(own.length > 80, String(own.length));
    const long = own.map((f) => [f, read(f).split('\n').length]).filter(([, lines]) => lines > 650);
    assert.deepStrictEqual(long, []);
});
