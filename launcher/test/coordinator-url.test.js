'use strict';
// A2 (Launcher retest 2026-12-16): after Settings saved proxyUrl
// "http://localhost:8090", every Coordinator call became
// "http://localhost:8090:8000/..." and failed ("Failed to parse URL").
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { coordinatorUrl, seg } = require('../coordinator-url');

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

test('values from the page are marked with seg() and encoded, so they cannot reach other routes', () => {
    assert.strictEqual(coordinatorUrl('http://localhost', 8000, '/queue/', seg('../../admin'), '/cancel'),
        'http://localhost:8000/queue/..%2F..%2Fadmin/cancel');
    assert.strictEqual(coordinatorUrl('http://localhost', 8000, '/agents/', seg('a b?c#d'), '/status'),
        'http://localhost:8000/agents/a%20b%3Fc%23d/status');
    // Order does not matter any more: literals stay literal, seg() is encoded.
    assert.strictEqual(coordinatorUrl('http://localhost', 8000, '/logs/', seg('postgres'), '?lines=', seg(50)),
        'http://localhost:8000/logs/postgres?lines=50');
    assert.strictEqual(coordinatorUrl('http://localhost', 8000, '/a/', seg('x'), seg('y')),
        'http://localhost:8000/a/xy');
});

test('a piece that is neither a literal string nor seg() is refused', () => {
    for (const bad of [42, null, undefined, {}, ['x']]) {
        assert.throws(() => coordinatorUrl('http://localhost', 8000, '/queue/', bad), /seg\(\)/, String(bad));
    }
});

test('a path prefix in the saved address is not kept (host and port only)', () => {
    assert.strictEqual(coordinatorUrl('http://hub.lan:8090/coordinator', 8000, '/health'), 'http://hub.lan:8000/health');
});

test('every main.js call site marks non-literal pieces with seg()', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
    const calls = [...src.matchAll(/coordinatorUrl\(serverUrl,\s*(\d+),\s*([^\n]*?)\)(?=[,;)]|\s*\{)/g)];
    // Every coordinatorUrl(serverUrl, ...) in main.js must be one the pattern
    // above parsed, so none escapes the check below. (Was a fixed floor of 24
    // call sites; #166 removed one, and an exact match is stricter.)
    const all = (src.match(/coordinatorUrl\(serverUrl\b/g) || []).length;
    assert.ok(all > 0, 'main.js calls coordinatorUrl(serverUrl, ...)');
    assert.strictEqual(calls.length, all, `parsed ${calls.length} of ${all} call sites`);
    for (const [, , rest] of calls) {
        // Split the arguments after the port at top-level commas.
        const args = []; let depth = 0, cur = '';
        for (const ch of rest) {
            if ('([{'.includes(ch)) depth++;
            if (')]}'.includes(ch)) depth--;
            if (ch === ',' && depth === 0) { args.push(cur.trim()); cur = ''; } else cur += ch;
        }
        if (cur.trim()) args.push(cur.trim());
        for (const a of args) {
            const literal = /^'[^']*'$/.test(a) || /^`[^`$]*`$/.test(a) || /^`\/api\/secrets\/\$\{encodeURIComponent\(key\)\}(\/rotate)?`$/.test(a);
            assert.ok(literal || /^seg\(/.test(a), `unmarked piece "${a}" in coordinatorUrl(serverUrl, ..., ${rest})`);
        }
    }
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
