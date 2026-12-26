// =============================================================================
// FILE: launcher/test/page-actions.test.js
// PURPOSE:
//   Tests for page-actions.js, the page's single click dispatcher:
//     - an allowed action is called with data-arg / data-arg2 as text;
//     - an element without data-arg calls the function with no arguments,
//       so default parameters still apply;
//     - an unknown name, or a name that isn't a function, is ignored;
//     - window.api actions go through the fixed API_ACTIONS table;
//     - every data-action in index.html is allowed, and every allowed
//       page action is used (the list stays in step with the page);
//     - page-actions.js is loaded before page.js, and both are packaged.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const { dispatch, PAGE_ACTIONS, API_ACTIONS } = require('../page-actions');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

// A minimal element: only the attribute methods dispatch() uses.
function el(attrs) {
    return {
        hasAttribute: (k) => Object.prototype.hasOwnProperty.call(attrs, k),
        getAttribute: (k) => (Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
    };
}

function fakeWindow() {
    const calls = [];
    const win = { calls, console: { warn: (m) => calls.push(['warn', m]) }, api: {} };
    for (const n of ['minimize', 'maximize', 'close', 'openExternal']) {
        win.api[n] = (...a) => calls.push([`api.${n}`, ...a]);
    }
    return win;
}

test('an allowed page action is called with its data-arg text', () => {
    const win = fakeWindow();
    win.restoreBackup = (...a) => win.calls.push(['restoreBackup', ...a]);
    dispatch(el({ 'data-action': 'restoreBackup', 'data-arg': '/b/<x>"y' }), win);
    assert.deepStrictEqual(win.calls, [['restoreBackup', '/b/<x>"y']]);
});

test('data-arg2 is passed as the second argument', () => {
    const win = fakeWindow();
    win.downloadModel = (...a) => win.calls.push(['downloadModel', ...a]);
    dispatch(el({ 'data-action': 'downloadModel', 'data-arg': 'm', 'data-arg2': 'gguf' }), win);
    assert.deepStrictEqual(win.calls, [['downloadModel', 'm', 'gguf']]);
});

test('no data-arg means no arguments, so defaults apply', () => {
    const win = fakeWindow();
    win.restoreBackup = (...a) => win.calls.push(['restoreBackup', a.length]);
    dispatch(el({ 'data-action': 'restoreBackup' }), win);
    assert.deepStrictEqual(win.calls, [['restoreBackup', 0]]);
});

test('unknown names and non-functions are ignored', () => {
    const win = fakeWindow();
    win.eval = () => win.calls.push(['eval']);
    win.switchTab = 'not a function';
    dispatch(el({ 'data-action': 'eval', 'data-arg': '1' }), win);
    dispatch(el({ 'data-action': 'switchTab' }), win);
    dispatch(el({ 'data-action': 'constructor' }), win);
    dispatch(el({ 'data-action': '__proto__' }), win);
    assert.ok(win.calls.every((c) => c[0] === 'warn'), JSON.stringify(win.calls));
    assert.strictEqual(win.calls.length, 4);
});

test('window.api actions use the fixed table', () => {
    const win = fakeWindow();
    dispatch(el({ 'data-action': 'api.minimize' }), win);
    dispatch(el({ 'data-action': 'api.openExternal', 'data-arg': 'https://nettrades.ai' }), win);
    assert.deepStrictEqual(win.calls, [['api.minimize'], ['api.openExternal', 'https://nettrades.ai']]);
});

test('every data-action in the page is allowed, and every allowed action is used', () => {
    const html = require('./page-source').pageSource();
    const used = new Set([...html.matchAll(/data-action="([^"]+)"/g)].map((m) => m[1]));
    const notAllowed = [...used].filter((n) => !PAGE_ACTIONS.has(n) && !(n in API_ACTIONS)).sort();
    assert.deepStrictEqual(notAllowed, []);
    // Both tables, so a search that finds too little fails here.
    const unused = [...PAGE_ACTIONS, ...Object.keys(API_ACTIONS)].filter((n) => !used.has(n)).sort();
    assert.ok(PAGE_ACTIONS.size > 0);
    assert.deepStrictEqual(unused, []);
});

test('page-actions.js is loaded before the page script, and both are packaged', () => {
    const html = read('index.html');
    const actions = html.indexOf('<script src="page-actions.js"></script>');
    const page = html.indexOf('<script src="page.js"></script>');
    assert.ok(actions > 0 && actions < page, 'page-actions.js must load before page.js');
    const files = JSON.parse(read('package.json')).build.files;
    for (const f of ['page-actions.js', 'page.js']) {
        assert.ok(files.includes(f), `package.json build.files must include ${f}`);
    }
});
