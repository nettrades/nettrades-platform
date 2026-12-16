'use strict';
const test = require('node:test');
const assert = require('node:assert');
const ea = require('../emergency-access');

test('login validator accepts plain logins and rejects SQL', () => {
    for (const ok of ['emergency', 'ops.admin', 'a', 'x_1-2']) assert.ok(ea.validateLogin(ok), ok);
    for (const bad of ['', 'Emergency', "x' OR 1=1 --", 'a;drop', '1abc', 'a'.repeat(33), null, 7]) {
        assert.ok(!ea.validateLogin(bad), String(bad));
    }
});

test('revokeScript refuses an invalid login', () => {
    assert.throws(() => ea.revokeScript("x' OR '1'='1"), /Invalid login/);
});

test('scripts use psql variables on stdin, never -c interpolation', () => {
    const r = ea.revokeScript('emergency');
    assert.match(r, /^\\set ON_ERROR_STOP on\n/);
    assert.match(r, /\n\\set login 'emergency'\n/);
    assert.match(r, /WHERE login = :'login';\n$/);
    const c = ea.createScript('Abc123', '2026-12-16 10:00:00');
    assert.match(c, /\n\\set pw 'Abc123'\n\\set valid '2026-12-16 10:00:00'\n/);
    assert.ok(!c.includes("crypt('Abc123'"), 'password must not be pasted into SQL');
});

test('a value that could close the \\set quotes is refused', () => {
    assert.throws(() => ea.createScript("x' \\! id", '2026-12-16 10:00:00'), /unsafe psql variable: pw/);
    assert.throws(() => ea.createScript('ok', "2026'"), /unsafe psql variable: valid/);
});

test('generatePassword: 24 alphanumerics, all different across calls', () => {
    const seen = new Set();
    for (let i = 0; i < 200; i++) {
        const p = ea.generatePassword();
        assert.match(p, /^[A-Za-z0-9]{24}$/);
        seen.add(p);
    }
    assert.strictEqual(seen.size, 200);
});

test('clampHours keeps break-glass access short', () => {
    assert.strictEqual(ea.clampHours('4'), 4);
    assert.strictEqual(ea.clampHours('abc'), ea.DEFAULT_HOURS);
    assert.strictEqual(ea.clampHours(0), ea.MIN_HOURS);
    assert.strictEqual(ea.clampHours(-5), ea.MIN_HOURS);
    assert.strictEqual(ea.clampHours(100000), ea.MAX_HOURS);
});
