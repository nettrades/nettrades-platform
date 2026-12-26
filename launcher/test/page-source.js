// =============================================================================
// FILE: launcher/test/page-source.js
// PURPOSE:
//   The source of the Launcher, for tests that check what it may or may not
//   do. The main process is main.js with every file of main/; the page is
//   index.html with the scripts that it loads. Both lists come from the files
//   themselves, so a check also covers a file that is added later.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.join(__dirname, '..');
const read = (file) => fs.readFileSync(path.join(ROOT, file), 'utf8');
const MAIN_FILES = ['main.js', ...fs.readdirSync(path.join(ROOT, 'main')).filter((f) => f.endsWith('.js')).sort().map((f) => `main/${f}`)];
const PAGE_SCRIPTS = [...read('index.html').matchAll(/<script src="([^"]+)"/g)].map((m) => m[1]);
const PAGE_FILES = ['index.html', ...PAGE_SCRIPTS];

const together = (files) => files.map(read).join('\n');
const mainSource = () => together(MAIN_FILES);
const pageSource = () => together(PAGE_FILES);

/** Whether the page can ask for something: window.api.name() goes to channel. */
const offers = (name, channel) => read('preload.js').includes(`\n    ${name}: '${channel}',\n`);

/** What a function or a handler in a source says, from where it begins to a line that ends it. */
function part(source, begins) {
    const at = source.indexOf(begins);
    if (at < 0) throw new Error(`not in the source: ${begins}`);
    const end = /\n[)}\]]+;?\n/g;
    end.lastIndex = at;
    const m = end.exec(source);
    return source.slice(at, m ? m.index + m[0].length : undefined);
}

/**
 * Something of the page without a browser: the scripts run with a document
 * that takes everything and shows nothing. Returns a function that gives the
 * value of an expression, for the functions that only decide something.
 */
function loadPage(files) {
    // What an element doesn't have until a script stores it: rows() in models-view.js.
    const NOT_THERE = [Symbol.iterator, 'known'];
    const inert = () => {
        const kept = new Map(); // what a script stored in it
        return new Proxy(function nothing() {}, {
            get: (_t, key) => (kept.has(key) ? kept.get(key) : key === Symbol.toPrimitive ? () => '' : NOT_THERE.includes(key) ? undefined : inert()),
            set: (_t, key, value) => { kept.set(key, value); return true; },
            apply: () => inert(),
            construct: () => inert(),
        });
    };
    const context = vm.createContext({ document: inert(), navigator: inert(), Intl, setTimeout: () => 0, setInterval: () => 0, queueMicrotask: () => {} });
    vm.runInContext('globalThis.window = globalThis;', context);
    context.api = inert();
    context.matchMedia = inert();
    for (const file of files) vm.runInContext(read(file), context, { filename: file });
    return (expression) => vm.runInContext(expression, context);
}

module.exports = { ROOT, loadPage, read, offers, part, mainSource, pageSource, MAIN_FILES, PAGE_FILES, PAGE_SCRIPTS };
