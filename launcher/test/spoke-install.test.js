'use strict';
// The spoke installer is given the registration token on its standard
// input (--token-file=-), never on the command line, and the line the
// Launcher logs never contains it (#189).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { spokeInstallArgs, validateSpokeInstall } = require('../spoke-install');

const TOKEN = 'abcdefghijklmnop0123456789';

test('the token is not an argument; the installer reads it from standard input', () => {
    const { args, stdin } = spokeInstallArgs('/x/install-spoke.sh', {
        hubHost: '10.0.0.2', token: TOKEN, nodeName: 'gpu-1', inferenceCapability: 'rpc_worker',
    });
    assert.ok(args.includes('--token-file=-'));
    assert.ok(!args.join(' ').includes(TOKEN));
    assert.ok(!args.some((a) => a.startsWith('--token=') || a === '--token'));
    assert.strictEqual(stdin, TOKEN + '\n');
    assert.deepStrictEqual(args, [
        '/x/install-spoke.sh', '--hub-host=10.0.0.2', '--token-file=-',
        '--inference-capability=rpc_worker', '--no-wireguard', '--node-name=gpu-1',
    ]);
});

test('the validation refuses bad values and never echoes the token', () => {
    assert.strictEqual(validateSpokeInstall({ hubHost: 'h', token: TOKEN }), null);
    assert.match(validateSpokeInstall({ hubHost: '', token: TOKEN }), /required/);
    assert.match(validateSpokeInstall({ hubHost: 'a b', token: TOKEN }), /hub host/);
    const bad = 'short;rm -rf';
    const err = validateSpokeInstall({ hubHost: 'h', token: bad });
    assert.match(err, /token/);
    assert.ok(!err.includes(bad));
    assert.match(validateSpokeInstall({ hubHost: 'h', token: TOKEN, inferenceCapability: 'x' }), /capability/);
    assert.match(validateSpokeInstall({ hubHost: 'h', token: TOKEN, nodeName: 'a/b' }), /node name/);
});

test('main.js uses the helper and writes the token to the installer\'s standard input', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
    assert.ok(!src.includes('`--token=${token}`'));
    assert.match(src, /require\('\.\/spoke-install'\)/);
    assert.match(src, /proc\.stdin\.end\(stdin\)/);
});

test('the helper is packaged', () => {
    const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
    assert.ok(pkg.build.files.includes('spoke-install.js'));
});
