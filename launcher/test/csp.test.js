// =============================================================================
// FILE: launcher/test/csp.test.js
// PURPOSE:
//   The Launcher page's Content Security Policy (#195), checked without a
//   browser:
//     - index.html sets the policy in a <meta http-equiv> tag;
//     - scripts may come only from the app's own files: script-src is
//       exactly 'self', with no 'unsafe-inline' or 'unsafe-eval';
//     - default-src, object-src and base-uri are 'none';
//     - the page's script files don't use eval or new Function, which the
//       policy would block anyway.
//   test-e2e/csp-smoke.js (npm run test:csp) loads the real page under the
//   policy in Electron.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

function policy() {
    const m = read('index.html').match(/<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]+)"/i);
    assert.ok(m, 'index.html must set a Content-Security-Policy meta tag');
    const directives = {};
    for (const part of m[1].split(';')) {
        const [name, ...values] = part.trim().split(/\s+/);
        if (name) directives[name] = values;
    }
    return directives;
}

test("scripts only from the app's own files", () => {
    assert.deepStrictEqual(policy()['script-src'], ["'self'"]);
});

test('default-src, object-src and base-uri are none', () => {
    const p = policy();
    for (const d of ['default-src', 'object-src', 'base-uri']) assert.deepStrictEqual(p[d], ["'none'"], d);
});

test('no unsafe-eval anywhere in the policy', () => {
    for (const [name, values] of Object.entries(policy())) {
        assert.ok(!values.includes("'unsafe-eval'"), `${name} allows unsafe-eval`);
    }
});

test('the page scripts do not use eval or new Function', () => {
    const scripts = [...read('index.html').matchAll(/<script src="([^"]+)"/g)].map((m) => m[1]);
    assert.ok(scripts.length > 40 && scripts.includes('page/start.js'), scripts.join());
    for (const f of scripts) {
        const src = read(f).replace(/\/\/.*$/gm, '');
        assert.ok(!/\beval\s*\(/.test(src), `${f} uses eval`);
        assert.ok(!/\bnew\s+Function\s*\(/.test(src), `${f} uses new Function`);
    }
});
