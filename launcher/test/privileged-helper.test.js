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

test('the main process runs sudo in one place, never with a password, and a script only from the checked folder', () => {
    const src = require('./page-source').mainSource();
    assert.ok(!/'scripts'\s*,\s*'wireguard-manager\.sh'/.test(src), 'never from the platform folder');
    // One call, with -n: where sudo would ask, it fails instead of asking.
    assert.strictEqual((src.match(/'sudo'/g) || []).length, 1);
    assert.match(src, /execFile\('sudo', \['-n', \.\.\.words\]/);
    // Windows has no sudo: WSL and Ubuntu are installed with its own question.
    assert.match(src, /for \(const \[name, words\] of \[\['install-wsl', '--install --no-distribution'\], \['install-ubuntu', '--install -d Ubuntu-24\.04'\]\]\)/);
    const uses = [...src.matchAll(/await asAdministrator\(([^)]*)\)/g)].map((m) => m[1]);
    assert.deepStrictEqual(uses, ['words', "['wg', 'show']", 'words']);
    assert.match(src, /const helper = resolvePrivilegedHelper\('wireguard-manager\.sh'\);\s*if \(!helper\.ok\) return [^\n]*\n[^\n]*\n\s*const words = \[helper\.path, /);
    const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
    assert.ok(pkg.build.files.includes('privileged-helper.js'));
});

test('the computers of the private network come from what `wg show` prints', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'main', 'vpn.js'), 'utf8');
    const peersOf = require('node:vm').runInNewContext(`(${require('./page-source').part(src, 'function peersOf(')})`);
    const said = `interface: wg0
  public key: AAAA=
  listening port: 51820

peer: BBBB=
  endpoint: 203.0.113.9:51820
  allowed ips: 10.10.10.2/32
  latest handshake: 1 minute, 4 seconds ago
  transfer: 1.20 MiB received, 3.10 MiB sent

peer: CCCC=
  allowed ips: 10.10.10.3/32
`;
    assert.deepStrictEqual(JSON.parse(JSON.stringify(peersOf(said))), [
        { key: 'BBBB=', address: '10.10.10.2/32', seen: '1 minute, 4 seconds ago' }, { key: 'CCCC=', address: '10.10.10.3/32', seen: '' }]);
    assert.strictEqual(peersOf('').length, 0);
});
