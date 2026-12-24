'use strict';
// The GPU worker installer (install-spoke.sh, #322) is given the
// Coordinator's join token on its standard input (--token-file=-), never on
// the command line, and the line the Launcher logs never contains it (#189).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { spokeInstallArgs, validateSpokeInstall } = require('../spoke-install');

// A join token: nte2.<enrolment token>.<the NODE authority's certificate>.
const TOKEN = `nte2.${'a'.repeat(43)}.${'B'.repeat(600)}`;

test('the token is not an argument; the installer reads it from standard input', () => {
    const { args, stdin } = spokeInstallArgs('/x/install-spoke.sh', {
        coordinator: '10.0.0.2', token: TOKEN, nodeName: 'gpu-1',
    });
    assert.ok(args.includes('--token-file=-'));
    assert.ok(!args.join(' ').includes(TOKEN));
    assert.ok(!args.some((a) => a.startsWith('--token=') || a === '--token'));
    assert.strictEqual(stdin, TOKEN + '\n');
    assert.deepStrictEqual(args, [
        '/x/install-spoke.sh', '--coordinator=10.0.0.2', '--token-file=-', '--node-name=gpu-1',
    ]);
    const https = spokeInstallArgs('/x/install-spoke.sh', { coordinator: 'https://coord.example.org:8443', token: TOKEN });
    assert.deepStrictEqual(https.args, ['/x/install-spoke.sh', '--coordinator=https://coord.example.org:8443', '--token-file=-']);
});

test('the validation refuses bad values and never echoes the token', () => {
    for (const coordinator of ['h', '10.0.0.2', 'coord.example.org', 'https://coord.example.org', 'https://10.44.0.1:9443']) {
        assert.strictEqual(validateSpokeInstall({ coordinator, token: TOKEN }), null, coordinator);
    }
    assert.match(validateSpokeInstall({ coordinator: '', token: TOKEN }), /required/);
    for (const coordinator of ['a b', 'http://10.0.0.1:8000', 'https://h/x', 'h;reboot', '-h']) {
        assert.match(validateSpokeInstall({ coordinator, token: TOKEN }), /Coordinator address/, coordinator);
    }
    // Anything but a join token is refused, and the message never repeats it.
    for (const bad of ['short;rm -rf', 'abcdefghijklmnop0123456789', `nte2.${'a'.repeat(43)}`, `nte2.a b.${'B'.repeat(600)}`]) {
        const err = validateSpokeInstall({ coordinator: 'h', token: bad });
        assert.match(err, /token/);
        assert.ok(!err.includes(bad));
    }
    assert.match(validateSpokeInstall({ coordinator: 'h', token: TOKEN, nodeName: 'a/b' }), /node name/);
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
