'use strict';
// #191: the Launcher runs a script with sudo only from the root-owned
// helper folder, and only when no ordinary user can change it.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { resolvePrivilegedHelper, HELPER_DIR, HELPERS } = require('../privileged-helper');

// A fake file system: path -> { uid, mode, type: 'dir' | 'file' | 'link' }.
function fakeFs(entries) {
    return {
        lstatSync(p) {
            const e = entries[p];
            if (!e) {
                const err = new Error(`ENOENT: ${p}`);
                err.code = 'ENOENT';
                throw err;
            }
            return {
                uid: e.uid,
                mode: e.mode,
                isDirectory: () => e.type === 'dir',
                isFile: () => e.type === 'file',
                isSymbolicLink: () => e.type === 'link',
            };
        },
    };
}

function goodTree(overrides = {}) {
    return {
        '/': { uid: 0, mode: 0o755, type: 'dir' },
        '/opt': { uid: 0, mode: 0o755, type: 'dir' },
        '/opt/nettrades': { uid: 0, mode: 0o755, type: 'dir' },
        '/opt/nettrades/libexec': { uid: 0, mode: 0o755, type: 'dir' },
        '/opt/nettrades/libexec/wireguard-manager.sh': { uid: 0, mode: 0o755, type: 'file' },
        ...overrides,
    };
}

test('a script a non-root user can write is refused (real file)', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'helper-'));
    try {
        fs.writeFileSync(path.join(dir, 'wireguard-manager.sh'), '#!/bin/bash\n', { mode: 0o755 });
        const r = resolvePrivilegedHelper('wireguard-manager.sh', { dir, platform: 'linux' });
        if (process.getuid() !== 0) {
            assert.strictEqual(r.ok, false);
            assert.match(r.error, /owned by root/);
        }
    } finally {
        fs.rmSync(dir, { recursive: true, force: true });
    }
});

test('a root-owned helper in a root-owned folder is accepted', () => {
    const r = resolvePrivilegedHelper('wireguard-manager.sh', { fs: fakeFs(goodTree()), platform: 'linux' });
    assert.deepStrictEqual(r, { ok: true, path: '/opt/nettrades/libexec/wireguard-manager.sh' });
    assert.strictEqual(HELPER_DIR, '/opt/nettrades/libexec');
});

const refusals = [
    ['the file is owned by a user', { '/opt/nettrades/libexec/wireguard-manager.sh': { uid: 1000, mode: 0o755, type: 'file' } }, /owned by root/],
    ['the file is group-writable', { '/opt/nettrades/libexec/wireguard-manager.sh': { uid: 0, mode: 0o775, type: 'file' } }, /writable/],
    ['the file is world-writable', { '/opt/nettrades/libexec/wireguard-manager.sh': { uid: 0, mode: 0o757, type: 'file' } }, /writable/],
    ['the file is a symbolic link', { '/opt/nettrades/libexec/wireguard-manager.sh': { uid: 0, mode: 0o777, type: 'link' } }, /link/],
    ['a parent folder is owned by a user', { '/opt/nettrades': { uid: 1000, mode: 0o755, type: 'dir' } }, /owned by root/],
    ['a parent folder is writable by others', { '/opt': { uid: 0, mode: 0o777, type: 'dir' } }, /writable/],
    ['a parent folder is a symbolic link', { '/opt/nettrades/libexec': { uid: 0, mode: 0o777, type: 'link' } }, /link/],
];
for (const [what, overrides, msg] of refusals) {
    test(`refused when ${what}`, () => {
        const r = resolvePrivilegedHelper('wireguard-manager.sh', { fs: fakeFs(goodTree(overrides)), platform: 'linux' });
        assert.strictEqual(r.ok, false);
        assert.match(r.error, msg);
    });
}

test('a missing helper is refused with the install hint', () => {
    const tree = goodTree();
    delete tree['/opt/nettrades/libexec/wireguard-manager.sh'];
    const r = resolvePrivilegedHelper('wireguard-manager.sh', { fs: fakeFs(tree), platform: 'linux' });
    assert.strictEqual(r.ok, false);
    assert.match(r.error, /not installed/);
});

test('only known helper names are run', () => {
    for (const name of ['other.sh', '../wireguard-manager.sh', 'x/wireguard-manager.sh', '']) {
        const r = resolvePrivilegedHelper(name, { fs: fakeFs(goodTree()), platform: 'linux' });
        assert.strictEqual(r.ok, false, name);
    }
    assert.deepStrictEqual(HELPERS, ['wireguard-manager.sh']);
});

test('only on Linux', () => {
    const r = resolvePrivilegedHelper('wireguard-manager.sh', { fs: fakeFs(goodTree()), platform: 'win32' });
    assert.strictEqual(r.ok, false);
});

test('main.js runs sudo only through the helper check, and the helper is packaged', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
    assert.ok(!src.includes("path.join(PROJECT_ROOT, 'scripts', 'wireguard-manager.sh')"));
    const sudoCalls = src.match(/spawn\('sudo', \[/g) || [];
    const checked = src.match(/spawn\('sudo', \[helper\.path,/g) || [];
    assert.ok(sudoCalls.length > 0);
    assert.strictEqual(checked.length, sudoCalls.length);
    const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
    assert.ok(pkg.build.files.includes('privileged-helper.js'));
});
