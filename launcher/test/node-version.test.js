'use strict';
// The Node.js version the Launcher needs (package.json "engines", which
// @electron/rebuild requires) and the one scripts/phase-system.sh installs
// come from one place: scripts/lib/node-version.sh. These tests keep them
// in step and check the version comparison the installer uses.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

const ROOT = path.join(__dirname, '..', '..');
const LIB = path.join(ROOT, 'scripts', 'lib', 'node-version.sh');
const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));

function sh(script, ...args) {
    return execFileSync('bash', ['-c', `source "${LIB}"; ${script}`, 'x', ...args], { encoding: 'utf8' }).trim();
}

test('package.json engines and the installer agree on the minimum', () => {
    const min = sh('echo "$NETTRADES_NODE_MIN"');
    const major = sh('echo "$NETTRADES_NODE_MAJOR"');
    assert.match(min, /^\d+\.\d+\.\d+$/);
    assert.strictEqual(pkg.engines && pkg.engines.node, `>=${min}`);
    assert.strictEqual(min.split('.')[0], major);
});

test('phase-system.sh installs the NodeSource line for that major version', () => {
    const s = fs.readFileSync(path.join(ROOT, 'scripts', 'phase-system.sh'), 'utf8');
    assert.match(s, /source "\$SCRIPT_DIR\/lib\/node-version\.sh"/);
    assert.match(s, /deb\.nodesource\.com\/node_\$\{NETTRADES_NODE_MAJOR\}\.x/);
    // The repository is signed and checked by apt; no remote script runs as root.
    assert.match(s, /signed-by=\/etc\/apt\/keyrings\/nodesource\.asc/);
    assert.doesNotMatch(s, /nodesource\.com\/setup_[^\s]*\s*\|\s*sudo/);
    assert.doesNotMatch(s, /setup_20\.x|Node\.js 20/);
});

test('node_version_ok compares versions numerically', () => {
    const ok = (v) => {
        try { execFileSync('bash', ['-c', `source "${LIB}"; node_version_ok "$1"`, 'x', v]); return true; } catch { return false; }
    };
    for (const v of ['22.12.0', 'v22.12.0', '22.12.1', '22.24.0', '23.0.0', '24.1.0', '100.0.0']) assert.strictEqual(ok(v), true, v);
    for (const v of ['22.11.9', 'v22.9.0', '20.19.0', '18.19.1', '', 'abc', '22', '22.x.0']) assert.strictEqual(ok(v), false, v);
});
