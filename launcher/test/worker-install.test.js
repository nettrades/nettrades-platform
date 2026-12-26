'use strict';
// What a person enters to make this computer a GPU worker. That the token is
// in no command, message or log is tested in deploy-control.test.js.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { validateWorkerInstall } = require('../worker-install');

// A join token: nte2.<enrolment token>.<the NODE authority's certificate>.
const TOKEN = `nte2.${'a'.repeat(43)}.${'B'.repeat(600)}`;

test('the validation refuses bad values and never echoes the token', () => {
    for (const coordinator of ['h', '10.0.0.2', 'coord.example.org', 'https://coord.example.org', 'https://10.44.0.1:9443']) {
        assert.strictEqual(validateWorkerInstall({ coordinator, token: TOKEN }), null, coordinator);
    }
    assert.match(validateWorkerInstall({ coordinator: '', token: TOKEN }), /required/);
    for (const coordinator of ['a b', 'http://10.0.0.1:8000', 'https://h/x', 'h;reboot', '-h']) {
        assert.match(validateWorkerInstall({ coordinator, token: TOKEN }), /Coordinator address/, coordinator);
    }
    // Anything but a join token is refused, and the message never repeats it.
    for (const bad of ['short;rm -rf', 'abcdefghijklmnop0123456789', `nte2.${'a'.repeat(43)}`, `nte2.a b.${'B'.repeat(600)}`]) {
        const err = validateWorkerInstall({ coordinator: 'h', token: bad });
        assert.match(err, /token/);
        assert.ok(!err.includes(bad));
    }
});

test('the helper is packaged', () => {
    const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
    assert.ok(pkg.build.files.includes('worker-install.js'));
});
