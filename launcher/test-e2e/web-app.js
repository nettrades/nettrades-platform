// =============================================================================
// FILE: launcher/test-e2e/web-app.js
// PURPOSE:
//   A small server that stands in for the app behind the Coordinator's web
//   pages (deploy/docker/nettrades-ui), for web-pages.js and web-chat.js. It
//   hands out the same files, with the policy the app sends (app/headers.py).
//   What the pages then ask for is answered by the test:
//
//     const site = await webApp({ '/': ['index.html', { user_name: 'Ada' }] },
//         (r) => (r.pathname === '/ui/health' ? r.json({ status: 'ok' }) : false));
//     const p = await visit(`${site.base}/`);
//     site.asked;   // ['GET /', 'GET /static/chat.js', ...]
//
//   r is { method, url, pathname, body, json, stream, res, req }: json(data, status)
//   answers at once, stream() starts an answer that is written piece by piece.
//   What the test doesn't answer (it returns false) is a file, or 404.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

const LAUNCHER = path.join(__dirname, '..');
const UI = path.join(LAUNCHER, '..', 'deploy', 'docker', 'nettrades-ui');
const read = (...name) => fs.readFileSync(path.join(...name), 'utf8');

// Text that would do something if a page ever read it as HTML.
const EVIL = `<img src=x onerror="document.title='owned'"><script>document.title='owned'</script>`;

const [, policyText] = /^PAGE_POLICY = \(\n([\s\S]*?)\n\)/m.exec(read(UI, 'app', 'headers.py'));
const POLICY = [...policyText.matchAll(/"([^"]*)"/g)].map((m) => m[1]).join('');

// The files the image takes from the Launcher (markdown.js and others).
const SHARED = [...read(UI, 'Dockerfile').matchAll(/^COPY launcher\/(\S+) \.\/static\/$/gm)].map((m) => m[1]);
SHARED.push('stix-two-math.woff2'); // it has a line of its own there

/** Fills in a page as the app does: {% if name %} and {{ name }}. */
function fill(name, values) {
    const escaped = (v) => String(v || '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
    return read(UI, 'templates', name)
        .replace(/\{% if (\w+) %\}([\s\S]*?)(?:\{% else %\}([\s\S]*?))?\{% endif %\}/g, (_, n, yes, no) => (values[n] ? yes : no || ''))
        .replace(/\{\{ (?:next or )?'?([\w/]+)'? \}\}/g, (_, n) => escaped(values[n]));
}

async function webApp(pages, answer) {
    const asked = [];
    const server = http.createServer((req, res) => {
        const { pathname } = new URL(req.url, 'http://x');
        asked.push(`${req.method} ${req.url}`);
        const head = (type, status = 200) => res.writeHead(status, { 'Content-Type': type, 'Content-Security-Policy': POLICY, 'Cache-Control': 'no-store' });
        const send = (type, body, status) => { head(type, status); res.end(body); };
        let body = '';
        req.on('data', (d) => { body += d; });
        req.on('end', () => {
            const json = (data, status) => send('application/json', JSON.stringify(data), status);
            const stream = () => { head('text/event-stream'); return res; };
            if (answer({ method: req.method, url: req.url, pathname, body, json, stream, res, req }) !== false) return undefined;
            if (pathname in pages) return send('text/html', fill(...pages[pathname]));
            const name = path.basename(pathname);
            const file = SHARED.includes(name) ? path.join(LAUNCHER, name) : path.join(UI, 'static', name);
            if (!pathname.startsWith('/static/') || !fs.existsSync(file)) return send('text/plain', 'not found', 404);
            return send({ '.css': 'text/css', '.json': 'application/json', '.png': 'image/png', '.woff2': 'font/woff2' }[path.extname(name)] || 'text/javascript', fs.readFileSync(file));
        });
    });
    await new Promise((r) => server.listen(0, '127.0.0.1', r));
    return { base: `http://127.0.0.1:${server.address().port}`, asked };
}

module.exports = { webApp, EVIL };
