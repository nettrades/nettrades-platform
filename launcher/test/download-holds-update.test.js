'use strict';
// An automatic update waits for the NODE downloads the Launcher started
// (ADR-041): it checks the ids in nodeDownloadIds. Every IPC handler that
// starts a download must record its id there, or an update can restart the
// Launcher mid-download (#311: the catalogue and first-run downloads).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const main = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');

// The body of each registerSafe('name', ...) handler, up to the next one.
function handlers() {
    const out = [];
    const re = /registerSafe\('([^']+)'/g;
    const starts = [];
    let m;
    while ((m = re.exec(main))) starts.push({ name: m[1], at: m.index });
    starts.forEach((s, i) => out.push({ name: s.name, body: main.slice(s.at, i + 1 < starts.length ? starts[i + 1].at : main.length) }));
    return out;
}

test('every handler that starts a NODE download records it for the update', () => {
    // Continuing a paused one starts it again.
    const starters = handlers().filter((h) => /\.download(Resume)?\(/.test(h.body));
    for (const name of ['node-catalog-download', 'node-download-resume']) assert.ok(starters.some((h) => h.name === name), `${name} starts a download`);
    for (const h of starters) {
        assert.match(h.body, /trackNodeDownload\(r\)/, `${h.name} records its download id`);
    }
});

test('trackNodeDownload adds the id of a download that started', () => {
    const i = main.indexOf('function trackNodeDownload(');
    assert.ok(i > 0, 'trackNodeDownload is defined');
    const src = main.slice(i, main.indexOf('\n}\n', i) + 2);
    const ids = new Set();
    // eslint-disable-next-line no-new-func
    const fn = new Function('nodeDownloadIds', `${src}; return trackNodeDownload;`)(ids);
    assert.strictEqual(fn({ success: true, data: { id: '0123456789abcdef' } }).success, true);
    fn({ success: false, error: 'x' });
    fn({ success: true, data: {} });
    fn(null);
    assert.deepStrictEqual([...ids], ['0123456789abcdef']);
});
