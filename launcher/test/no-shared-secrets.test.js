'use strict';
// =============================================================================
// Issues #166 and #269: the Launcher signs in to nothing with a password that
// it finds on the Coordinator, and secret values never reach its page.
//
// It used to read an administrator's password from the Coordinator's .env for
// one screen. That screen is gone, and with it every such setting: a person
// signs in on the Coordinator's web pages (ADR-034), and an administrator
// connects business systems there (ADR-043).
//
// The files are checked in their source text, as other tests here do: they
// need Electron or a browser to run.
// =============================================================================
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const read = (f) => fs.readFileSync(path.join(ROOT, f), 'utf8');
const { files } = JSON.parse(read('package.json')).build;
// A whole folder of our own is named as "folder/**".
const ours = files.filter((f) => typeof f === 'string').flatMap((f) => (f.endsWith('/**') && !f.startsWith('node_modules')
    ? fs.readdirSync(path.join(ROOT, f.slice(0, -3))).map((name) => `${f.slice(0, -3)}/${name}`) : [f]));
const shipped = ours.filter((f) => /^([\w-]+\/)?[\w-]+\.(js|html)$/.test(f));

test('the list of shipped files is read', () => {
    assert.ok(shipped.length > 80, String(shipped.length));
    for (const f of ['main.js', 'main/coordinator.js', 'preload.js', 'page/shell.js', 'index.html']) assert.ok(shipped.includes(f), f);
    for (const f of shipped) assert.ok(fs.existsSync(path.join(ROOT, f)), `${f} exists`);
});

test('no file knows an administrator password, and none falls back to a default', () => {
    for (const f of shipped) {
        const text = read(f);
        assert.doesNotMatch(text, /ODOO_|ADMIN_PASSWORD|PROXY_API_KEY|ENTERPRISE_BACKEND/, f);
        assert.doesNotMatch(text, /(\|\||\?\?)\s*'(admin|changeit|changeme|password)'/, f);
    }
});

test('Odoo appears only as a business system that an administrator connects', () => {
    for (const f of shipped.filter((f) => f !== 'connections-admin.js')) {
        // "-U odoo" is the name of PostgreSQL's administrator.
        assert.doesNotMatch(read(f).replaceAll('pg_isready -U odoo', ''), /odoo/i, f);
        assert.doesNotMatch(read(f), /\b8069\b|\/jsonrpc|gpu\.node/, f);
    }
});

test('no handler lists, returns or changes a secret of the Coordinator', () => {
    const all = shipped.map(read).join('\n');
    for (const gone of ['get-credentials', 'get-credential-value', 'rotate-credential', '/api/secrets',
        'install-modules', 'enterprise-backend', 'viewCredential', 'regenerateCredentials']) {
        assert.ok(!all.includes(gone), gone);
    }
});
