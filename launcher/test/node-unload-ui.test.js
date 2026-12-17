'use strict';
// Launcher retest A4: a loaded model could not be stopped.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

test('the loaded model\'s card offers Stop, wired through preload and main', () => {
    const html = require('./page-source').pageSource();
    assert.match(html, /async function stopNodeModel\(/);
    assert.match(html, /window\.api\.nodeUnloadModel\(/);
    assert.match(html, /r\.loaded === m\.id[\s\S]{0,600}stopNodeModel\(/);
    assert.match(read('preload.js'), /nodeUnloadModel:\s*\(\)\s*=>\s*ipcRenderer\.invoke\('node-unload-model'\)/);
    assert.match(read('main.js'), /registerSafe\('node-unload-model'/);
});
