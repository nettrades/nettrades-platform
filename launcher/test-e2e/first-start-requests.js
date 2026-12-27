// =============================================================================
// FILE: launcher/test-e2e/first-start-requests.js
// PURPOSE:
//   Starts the real Launcher (main.js) with a new, empty profile and checks
//   that it contacts nothing outside this computer: a person who chose to
//   keep everything on their own computer has not agreed to any request yet.
//
//   All its network traffic goes through a proxy started here, which refuses
//   every request and records the host. Chromium never sends requests for
//   this computer (localhost) to a proxy, so anything recorded is outside.
//
//   No other program can be found while it starts (an empty PATH): on a new
//   computer there is no Docker, no WSL and no Python, and the Launcher must
//   start all the same (ADR-025).
//
//   Spelling is checked from the first start on, with the dictionaries of the
//   package. On a new checkout, get them first: npm run bundle:dictionaries
//
//   Prints a JSON summary and exits 1 when a host was contacted, when the
//   Launcher did not start, or when it doesn't check spelling.
//
//   Run: npm run test:first-start  (needs a display; on a headless Linux
//   CI runner, run it under xvfb-run). NT_WATCH_SECONDS=60 watches longer.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const WATCH_MS = Number(process.env.NT_WATCH_SECONDS || 20) * 1000;

async function main() {
    const contacted = new Map();
    const record = (host) => contacted.set(host, (contacted.get(host) || 0) + 1);
    const proxy = http.createServer((req, res) => {
        let host = req.url;
        try { host = new URL(req.url).host; } catch { /* keep the raw address */ }
        record(host);
        res.writeHead(502).end();
    });
    proxy.on('connect', (req, socket) => {
        record(req.url);
        socket.on('error', () => {});
        socket.end('HTTP/1.1 502 Bad Gateway\r\n\r\n');
    });
    await new Promise((done) => proxy.listen(0, '127.0.0.1', done));
    const address = `http://127.0.0.1:${proxy.address().port}`;

    // A profile and home folder of its own: a first start, and nothing of the
    // person running this test is read or changed.
    const home = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-first-start-'));
    const empty = path.join(home, 'no-programs');
    fs.mkdirSync(empty);
    const args = [ROOT, `--proxy-server=${address}`, `--user-data-dir=${path.join(home, 'profile')}`];
    if (process.platform === 'linux') args.push('--no-sandbox', '--ozone-platform=x11');
    const child = spawn(require('electron'), args, {
        env: {
            ...process.env,
            HOME: home,
            PATH: empty,
            XDG_CONFIG_HOME: path.join(home, 'config'),
            XDG_CACHE_HOME: path.join(home, 'cache'),
            XDG_DATA_HOME: path.join(home, 'data'),
            LANG: 'en_GB.UTF-8', // a language that has a dictionary: checking spelling asks nobody either (#411)
            LANGUAGE: 'en_GB',
            HTTP_PROXY: address,
            HTTPS_PROXY: address,
            NO_PROXY: 'localhost,127.0.0.1,::1',
            NETTRADES_NO_NODE_DAEMON: '1',
        },
        stdio: ['ignore', 'pipe', 'pipe'],
    });
    let output = '';
    child.stdout.on('data', (d) => { output += d; });
    child.stderr.on('data', (d) => { output += d; });
    const exited = new Promise((done) => child.on('exit', (code) => done(code)));
    const early = await Promise.race([exited, new Promise((done) => setTimeout(done, WATCH_MS, 'running'))]);
    child.kill('SIGTERM');
    await Promise.race([exited, new Promise((done) => setTimeout(done, 5000))]);
    child.kill('SIGKILL');
    proxy.closeAllConnections();
    proxy.close();
    fs.rmSync(home, { recursive: true, force: true });

    const started = early === 'running' && /NETTRADES Launcher \S+ started/.test(output) && !/circular dependency/.test(output);
    const spelling = process.platform === 'darwin' || /Spelling is checked in: en-GB/.test(output);
    const summary = { started, spelling, watchedSeconds: WATCH_MS / 1000, contacted: Object.fromEntries(contacted) };
    console.log(JSON.stringify(summary, null, 2));
    if (!started || !spelling) console.error(output.slice(-3000));
    process.exit(started && spelling && contacted.size === 0 ? 0 : 1);
}

main();
