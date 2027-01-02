// =============================================================================
// FILE: launcher/page-protocol.js
// PURPOSE:
//   The Launcher's page has an address of its own, app://launcher/index.html,
//   and not one of a file. So the window can't open a file of this computer by
//   its address, and the packaged Launcher switches off what Electron otherwise
//   allows to every file: page (grantFileProtocolExtraPrivileges).
//
//   Only the files that index.html names are given out, and index.html itself:
//   its scripts, styles and pictures, and the font that formulas.css names. Nothing else of the Launcher, no other
//   host, and only to read.
//
//     register(protocol)   before the app is ready: what the scheme may do
//     serve(protocol)      when it is ready
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');

const SCHEME = 'app';
const HOST = 'launcher';
const PAGE_URL = `${SCHEME}://${HOST}/index.html`;
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.woff2': 'font/woff2' };
const FONT = 'stix-two-math.woff2';

/** The files that a page names: src="..." and href="..." without an address in front. */
function named(html) {
    return new Set([...html.matchAll(/\s(?:src|href)="([\w./-]+\.(?:js|css|svg|png))"/g)].map((m) => m[1]));
}

/** Answers for the files in folder: what index.html names, and index.html. */
function answers(folder) {
    let given = null;
    return async (request) => {
        const url = new URL(request.url);
        const file = url.pathname.slice(1);
        if (request.method !== 'GET' || url.host !== HOST) return new Response(null, { status: 404 });
        given ||= named(await fs.readFile(path.join(folder, 'index.html'), 'utf8')).add('index.html').add(FONT);
        if (!given.has(file)) return new Response(null, { status: 404 });
        return new Response(await fs.readFile(path.join(folder, file)), {
            headers: { 'Content-Type': `${TYPES[path.extname(file)]}; charset=utf-8`, 'X-Content-Type-Options': 'nosniff' },
        });
    };
}

// standard: 'self' in the page's rules means this address. secure: it may write
// to the clipboard, as an https page may.
const register = (protocol) => protocol.registerSchemesAsPrivileged([{ scheme: SCHEME, privileges: { standard: true, secure: true } }]);
const serve = (protocol) => protocol.handle(SCHEME, answers(__dirname));

module.exports = { PAGE_URL, named, answers, register, serve };
