'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vb = require('../build-scripts/verify-node-bundle');

function elf(machine) {
    const b = Buffer.alloc(64);
    b.writeUInt32BE(0x7f454c46, 0); b[4] = 2; b[5] = 1; // ELF64, little-endian
    b.writeUInt16LE(machine, 18);
    return b;
}
function pe(machine) {
    const b = Buffer.alloc(256);
    b.writeUInt16LE(0x5a4d, 0); b.writeUInt32LE(0x80, 0x3c);
    b.writeUInt32LE(0x00004550, 0x80); b.writeUInt16LE(machine, 0x84);
    return b;
}
function macho(cpu) {
    const b = Buffer.alloc(32);
    b.writeUInt32LE(0xfeedfacf, 0); b.writeUInt32LE(cpu, 4);
    return b;
}

test('binaryArch reads ELF, PE and Mach-O headers', () => {
    assert.strictEqual(vb.binaryArch(elf(0x3e)), 'x64');
    assert.strictEqual(vb.binaryArch(elf(0xb7)), 'arm64');
    assert.strictEqual(vb.binaryArch(pe(0x8664)), 'x64');
    assert.strictEqual(vb.binaryArch(pe(0xaa64)), 'arm64');
    assert.strictEqual(vb.binaryArch(macho(0x0100000c)), 'arm64');
    assert.strictEqual(vb.binaryArch(macho(0x01000007)), 'x64');
    assert.throws(() => vb.binaryArch(Buffer.from('#!/bin/sh\necho hi\n')), /unknown executable format/);
});

function bundle(files) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nb-'));
    for (const [name, data] of Object.entries(files)) {
        fs.writeFileSync(path.join(dir, name), data);
        fs.chmodSync(path.join(dir, name), name === 'VERSION' ? 0o644 : 0o755);
    }
    return dir;
}

test('checkBundle accepts a complete bundle for the packaged arch', () => {
    const d = bundle({ 'nettrades-node': elf(0x3e), 'llama-server': elf(0x3e), 'python.zip': Buffer.alloc(1e6), VERSION: 'v1\n' });
    assert.deepStrictEqual(vb.checkBundle(d, { platform: 'linux', arch: 'x64' }), []);
    const w = bundle({ 'nettrades-node.exe': pe(0x8664), 'llama-server.exe': pe(0x8664), 'tunnel.dll': pe(0x8664), 'wireguard.dll': pe(0x8664), 'python.zip': Buffer.alloc(1e6), VERSION: 'v1' });
    assert.deepStrictEqual(vb.checkBundle(w, { platform: 'win32', arch: 'x64' }), []);
});

test('checkBundle refuses a missing directory, missing files, wrong arch and a non-executable', () => {
    assert.match(vb.checkBundle('/nonexistent/node', { platform: 'linux', arch: 'x64' })[0], /does not exist/);
    const missing = bundle({ 'nettrades-node': elf(0x3e) });
    const p1 = vb.checkBundle(missing, { platform: 'linux', arch: 'x64' });
    assert.ok(p1.includes('missing llama-server'), p1.join('; '));
    assert.ok(p1.includes('missing or empty VERSION'), p1.join('; '));
    const wrong = bundle({ 'nettrades-node': elf(0xb7), 'llama-server': elf(0x3e), 'python.zip': Buffer.alloc(1e6), VERSION: 'v1' });
    assert.deepStrictEqual(vb.checkBundle(wrong, { platform: 'linux', arch: 'x64' }), ['nettrades-node is built for arm64, but this package is x64']);
    const noexec = bundle({ 'nettrades-node': elf(0x3e), 'llama-server': elf(0x3e), 'python.zip': Buffer.alloc(1e6), VERSION: 'v1' });
    fs.chmodSync(path.join(noexec, 'llama-server'), 0o644);
    assert.deepStrictEqual(vb.checkBundle(noexec, { platform: 'linux', arch: 'x64' }), ['llama-server is not executable']);
});

test('a Windows installer has WireGuard, for its own architecture', () => {
    const w = bundle({ 'nettrades-node.exe': pe(0x8664), 'llama-server.exe': pe(0x8664), 'tunnel.dll': pe(0xaa64), 'python.zip': Buffer.alloc(1e6), VERSION: 'v1' });
    assert.deepStrictEqual(vb.checkBundle(w, { platform: 'win32', arch: 'x64' }), [
        'tunnel.dll is built for arm64: run scripts/windows/fetch-wireguard-dlls.sh',
        'wireguard.dll is missing: run scripts/windows/fetch-wireguard-dlls.sh']);
});

test('afterPack throws when the bundle is missing', async () => {
    const ctx = { electronPlatformName: 'linux', arch: 1, appOutDir: '/nonexistent', packager: { getResourcesDir: (d) => path.join(d, 'resources') } };
    await assert.rejects(vb(ctx), /Node bundle check failed for linux-x64/);
});
