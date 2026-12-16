'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

// Every channel the preload invokes must have a handler in main.js;
// otherwise the button behind it throws "No handler registered".
test('every ipcRenderer.invoke channel in preload.js has a handler in main.js', () => {
    const invoked = new Set([...read('preload.js').matchAll(/ipcRenderer\.invoke\(\s*'([^']+)'/g)].map((m) => m[1]));
    const main = read('main.js');
    const handled = new Set([...main.matchAll(/(?:registerSafe|ipcMain\.handle)\(\s*'([^']+)'/g)].map((m) => m[1]));
    assert.ok(invoked.size > 100, `parsed only ${invoked.size} preload channels`);
    const missing = [...invoked].filter((c) => !handled.has(c)).sort();
    assert.deepStrictEqual(missing, []);
});
