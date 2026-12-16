// =============================================================================
// FILE: launcher/test/open-app-url.test.js
// PURPOSE:
//   The "Open <app>" buttons build a URL from the saved server URL and the
//   app's port. The server URL may already carry a port (the default is
//   http://localhost:8090), a path, or no scheme at all; string-joining
//   "${serverUrl}:${port}" produced URLs such as http://localhost:8090:3001,
//   which shell.openExternal cannot open and main.js refuses. appUrl() must
//   produce a URL that isSafeExternalUrl accepts, or null.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { isSafeExternalUrl } = require('../external-url');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');

function extractFunction(name) {
    const start = html.indexOf(`function ${name}(`);
    assert.ok(start >= 0, `index.html defines ${name}()`);
    let depth = 0;
    for (let i = html.indexOf('{', start); i < html.length; i++) {
        if (html[i] === '{') depth++;
        if (html[i] === '}' && --depth === 0) return html.slice(start, i + 1);
    }
    throw new Error(`unterminated ${name}()`);
}

const ctx = { URL };
vm.runInNewContext(`${extractFunction('appUrl')}; this.appUrl = appUrl;`, ctx);
const { appUrl } = ctx;

test('appUrl replaces the port of the saved server URL', () => {
    const cases = [
        ['http://localhost:8090', 3001, 'http://localhost:3001/'],
        ['http://localhost', 3001, 'http://localhost:3001/'],
        ['http://localhost:8080/', 8069, 'http://localhost:8069/'],
        ['http://192.168.1.10:8090/api/v1', 3002, 'http://192.168.1.10:3002/'],
        ['https://node.example.org', 8000, 'https://node.example.org:8000/'],
        ['192.168.1.10', 3001, 'http://192.168.1.10:3001/'],
        ['node.local:8090', 3001, 'http://node.local:3001/'],
        ['  http://[::1]:8090  ', 3001, 'http://[::1]:3001/'],
    ];
    for (const [server, port, expected] of cases) {
        const url = appUrl(server, port);
        assert.strictEqual(url, expected, `${server} + ${port}`);
        assert.ok(isSafeExternalUrl(url), `${url} passes the main-process check`);
    }
});

test('appUrl returns null for a server URL it cannot use', () => {
    for (const bad of ['', null, undefined, 'file:///etc/passwd', 'javascript:alert(1)', 'http://', 'http://user:pw@host']) {
        assert.strictEqual(appUrl(bad, 3001), null, String(bad));
    }
    assert.strictEqual(appUrl('http://localhost', undefined), null, 'unknown app has no port');
});

test('openApp builds its URL with appUrl and reports failure', () => {
    const body = extractFunction('openApp');
    assert.match(body, /appUrl\(/);
    assert.doesNotMatch(body, /`\$\{serverUrl\}:/, 'no string-joined host:port');
    assert.match(body, /showToast\(/, 'a link that cannot be opened is reported, not dropped');
});
