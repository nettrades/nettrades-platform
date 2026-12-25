'use strict';
// Launcher retest A4: a loaded model could not be stopped.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

test('the loaded model\'s row offers Stop, wired through preload and main', () => {
    // test-e2e/models.js presses it on the screen.
    const row = read('models-view.js').match(/function modelRow\([\s\S]*?\n    \}\n/)[0];
    assert.match(row, /loaded === m\.id \? 'running'/);
    assert.match(row, /is === 'running' && button\('Stop', 'btn-secondary', \(\) => store\.stop\(\)/);
    assert.match(read('models-store.js'), /async function stop\(\) \{\s*const r = await call\('nodeUnloadModel'\);/);
    assert.match(read('preload.js'), /nodeUnloadModel:\s*\(\)\s*=>\s*ipcRenderer\.invoke\('node-unload-model'\)/);
    assert.match(read('main.js'), /registerSafe\('node-unload-model'/);
});
