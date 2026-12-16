'use strict';
// A2 (Launcher retest 2026-12-16): after Settings saved proxyUrl
// "http://localhost:8090", every Coordinator call became
// "http://localhost:8090:8000/..." and failed ("Failed to parse URL").
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { coordinatorUrl } = require('../coordinator-url');

test('the saved port is replaced, not appended', () => {
    assert.strictEqual(coordinatorUrl('http://localhost:8090', 8000, '/queue/list'), 'http://localhost:8000/queue/list');
    assert.strictEqual(coordinatorUrl('http://localhost', 8069, '/web/health'), 'http://localhost:8069/web/health');
});

test('scheme, host and IPv6 are kept; a missing scheme means http', () => {
    assert.strictEqual(coordinatorUrl('https://hub.example.com', 8000, '/alerts'), 'https://hub.example.com:8000/alerts');
    assert.strictEqual(coordinatorUrl('192.168.1.10:8090', 8090, '/jsonrpc'), 'http://192.168.1.10:8090/jsonrpc');
    assert.strictEqual(coordinatorUrl('  localhost  ', 8000, '/health'), 'http://localhost:8000/health');
    assert.strictEqual(coordinatorUrl('http://[::1]:8090', 8000, '/health'), 'http://[::1]:8000/health');
    assert.strictEqual(coordinatorUrl('http://hub.lan:8090/some/path?x=1#y', 8000, '/health'), 'http://hub.lan:8000/health');
});

test('path segments from the page are encoded, so they cannot reach other routes', () => {
    assert.strictEqual(coordinatorUrl('http://localhost', 8000, '/queue/', '../../admin', '/cancel'),
        'http://localhost:8000/queue/..%2F..%2Fadmin/cancel');
    assert.strictEqual(coordinatorUrl('http://localhost', 8000, '/agents/', 'a b?c#d', '/status'),
        'http://localhost:8000/agents/a%20b%3Fc%23d/status');
});

test('unusable addresses are refused with a clear message', () => {
    for (const bad of ['', null, undefined, 'file:///etc/passwd', 'javascript:alert(1)', 'http://u:p@host', 'http://', 'ht tp://x']) {
        assert.throws(() => coordinatorUrl(bad, 8000, '/health'), /Coordinator address/, String(bad));
    }
    assert.throws(() => coordinatorUrl('http://localhost', 70000, '/health'), /port/);
    assert.throws(() => coordinatorUrl('http://localhost', 8000, 'health'), /path/);
});

test('main.js no longer appends a port to the saved address', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
    assert.deepStrictEqual(src.match(/\$\{serverUrl\}:\d/g) || [], []);
});
