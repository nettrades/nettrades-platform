// =============================================================================
// FILE: launcher/test/inline-script-ratchet.test.js
// PURPOSE:
//   Step 1 of moving the Launcher page to a strict Content Security Policy
//   (issue #195). A strict policy (script-src 'self') blocks inline scripts
//   and inline event handlers such as onclick="...", so both have to leave
//   index.html before the policy can be turned on.
//
//   This test is a ratchet: it fails if the page (index.html and page.js)
//   gains an inline event handler, or index.html an inline <script> block. Each PR that moves handlers or
//   script into files lowers the baseline below, so the limit only goes
//   down. When both baselines reach 0, the policy can be enforced.
//
//   Counted:
//     - inline event handlers: any " on<event>=" attribute, including the
//       ones built inside JavaScript template strings in index.html;
//     - inline scripts: <script> tags without a src attribute.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

// Lower these numbers as handlers and script move out of index.html.
// Never raise them.
const MAX_INLINE_HANDLERS = 0;
const MAX_INLINE_SCRIPTS = 0;

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
// Handlers can also be built in the page script's templates, so count those
// in index.html and page.js together.
const page = require('./page-source').pageSource();

function countInlineHandlers(text) {
    // " onclick=", " onchange =", ... : an attribute name starting with "on",
    // preceded by whitespace so words like "button=" or "json=" don't match.
    return (text.match(/\son[a-z]+\s*=/gi) || []).length;
}

function countInlineScripts(text) {
    // <script> or <script type="..."> without a src attribute.
    return [...text.matchAll(/<script\b([^>]*)>/gi)].filter((m) => !/\bsrc\s*=/i.test(m[1])).length;
}

test('the counters recognise handlers and inline scripts', () => {
    assert.strictEqual(countInlineHandlers('<b onclick="x()">'), 1);
    assert.strictEqual(countInlineHandlers('`<b onChange = "x()">`'), 1);
    assert.strictEqual(countInlineHandlers('<b data-action="x" class="button">'), 0);
    assert.strictEqual(countInlineScripts('<script>a()</script><script src="b.js"></script>'), 1);
    assert.strictEqual(countInlineScripts('<script type="module">a()</script>'), 1);
});

test(`the page has at most ${MAX_INLINE_HANDLERS} inline event handlers`, () => {
    const n = countInlineHandlers(page);
    assert.ok(n <= MAX_INLINE_HANDLERS,
        `the page has ${n} inline event handlers; the limit is ${MAX_INLINE_HANDLERS}. ` +
        'Use data-action (page-actions.js) instead of on*= attributes (issue #195).');
});

test(`index.html has at most ${MAX_INLINE_SCRIPTS} inline script blocks`, () => {
    const n = countInlineScripts(html);
    assert.ok(n <= MAX_INLINE_SCRIPTS,
        `index.html has ${n} inline <script> blocks; the limit is ${MAX_INLINE_SCRIPTS}. ` +
        'Put new code in a file under launcher/ and load it with <script src>.');
});
