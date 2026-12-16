'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { isSafeExternalUrl } = require('../external-url');

test('http and https links used by the Launcher are allowed', () => {
    for (const u of ['https://github.com/nettrades/nettrades-platform', 'https://nettrades.ai',
        'https://docs.nettrades.ai', 'http://localhost:3002/admin', 'http://192.168.1.20:8069']) {
        assert.ok(isSafeExternalUrl(u), u);
    }
});

test('other schemes, credentials and junk are refused', () => {
    for (const u of ['file:///etc/passwd', 'file://C:/Windows/System32/calc.exe', 'smb://host/share',
        'ms-msdt:/id PCWDiagnostic', 'javascript:alert(1)', 'data:text/html,x', 'vbscript:x',
        'https://user:pass@example.com', 'http://evil@example.com', 'not a url', '', null, 42,
        'https://' + 'a'.repeat(2050)]) {
        assert.ok(!isSafeExternalUrl(u), String(u).slice(0, 40));
    }
});
