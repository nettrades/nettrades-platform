// =============================================================================
// FILE: launcher/build-scripts/verify-node-bundle.js
// PURPOSE:
//   electron-builder `afterPack` hook (issue #99). Fails the build when the
//   packed app does not carry a usable Node bundle in <resources>/node:
//
//     nettrades-node[.exe]   the Go daemon       (node-daemon.js daemonBinary)
//     llama-server[.exe]       the inference engine (found next to the daemon)
//     tunnel.dll, wireguard.dll  WireGuard, on Windows
//     VERSION                  bundle version       (node-daemon.js bundledVersion)
//
//   and both executables are built for the architecture being packaged.
//
//   Why: extraResources copies resources/node/${os}-${arch}. If
//   scripts/build-node-bundle.sh was not run for that target, electron-builder
//   copies nothing and would ship an installer whose Node cannot start. That
//   must be a build error, not a support ticket. The same counts for the
//   spelling dictionaries (fetch-dictionaries.js).
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// =============================================================================
'use strict';

const fs = require('fs');
const path = require('path');
const { checkDictionaries } = require('./fetch-dictionaries');

// electron-builder's Arch enum: ia32=0, x64=1, armv7l=2, arm64=3, universal=4.
const ARCH_NAMES = { 0: 'ia32', 1: 'x64', 2: 'armv7l', 3: 'arm64', 4: 'universal' };

/**
 * The CPU architecture of an executable ('x64', 'arm64', or another string),
 * read from its ELF, PE or Mach-O header. Throws on anything else.
 */
function binaryArch(buf) {
    if (buf.length >= 20 && buf.readUInt32BE(0) === 0x7f454c46) { // ELF
        const machine = buf[5] === 2 ? buf.readUInt16BE(18) : buf.readUInt16LE(18);
        return { 0x3e: 'x64', 0xb7: 'arm64', 0x03: 'ia32', 0x28: 'armv7l' }[machine] || `elf-machine-0x${machine.toString(16)}`;
    }
    if (buf.length >= 64 && buf.readUInt16LE(0) === 0x5a4d) { // MZ / PE
        const pe = buf.readUInt32LE(0x3c);
        if (pe + 6 > buf.length || buf.readUInt32LE(pe) !== 0x00004550) throw new Error('not a PE file');
        const machine = buf.readUInt16LE(pe + 4);
        return { 0x8664: 'x64', 0xaa64: 'arm64', 0x14c: 'ia32' }[machine] || `pe-machine-0x${machine.toString(16)}`;
    }
    if (buf.length >= 8 && buf.readUInt32LE(0) === 0xfeedfacf) { // 64-bit Mach-O, little-endian
        const cpu = buf.readUInt32LE(4);
        return { 0x01000007: 'x64', 0x0100000c: 'arm64' }[cpu] || `macho-cpu-0x${cpu.toString(16)}`;
    }
    if (buf.length >= 4 && buf.readUInt32BE(0) === 0xcafebabe) return 'universal'; // fat Mach-O
    throw new Error('unknown executable format');
}

function readHead(file, n = 4096) {
    const fd = fs.openSync(file, 'r');
    try {
        const buf = Buffer.alloc(n);
        const got = fs.readSync(fd, buf, 0, n, 0);
        return buf.subarray(0, got);
    } finally {
        fs.closeSync(fd);
    }
}

/**
 * Check <nodeDir> for a bundle built for `arch` on `platform`
 * ('win32' | 'darwin' | 'linux'). Returns a list of problems (empty = OK).
 */
function checkBundle(nodeDir, { platform, arch }) {
    const exe = platform === 'win32' ? '.exe' : '';
    const problems = [];
    if (!fs.existsSync(nodeDir)) {
        return [`${nodeDir} does not exist: run scripts/build-node-bundle.sh for this target first`];
    }
    for (const name of [`nettrades-node${exe}`, `llama-server${exe}`]) {
        const file = path.join(nodeDir, name);
        let st;
        try { st = fs.statSync(file); } catch (_) { problems.push(`missing ${name}`); continue; }
        if (!st.isFile() || st.size === 0) { problems.push(`${name} is empty or not a file`); continue; }
        if (platform !== 'win32' && (st.mode & 0o111) === 0) problems.push(`${name} is not executable`);
        let got;
        try { got = binaryArch(readHead(file)); } catch (e) { problems.push(`${name}: ${e.message}`); continue; }
        if (got !== arch && !(got === 'universal' && platform === 'darwin')) {
            problems.push(`${name} is built for ${got}, but this package is ${arch}`);
        }
    }
    // WireGuard, which joins the computer to a Coordinator that isn't on its network.
    for (const name of platform === 'win32' ? ['tunnel.dll', 'wireguard.dll'] : []) {
        const file = path.join(nodeDir, name);
        let got = '';
        try { got = binaryArch(readHead(file)); } catch (_) { /* not there, or no program file */ }
        if (got !== arch) problems.push(`${name} is ${got ? `built for ${got}` : 'missing'}: run scripts/windows/fetch-wireguard-dlls.sh`);
    }
    // Python for the code that a model writes (#648). The NODE checks its SHA-256.
    const python = path.join(nodeDir, 'python.zip');
    if (!fs.existsSync(python) || fs.statSync(python).size < 1e6) problems.push('missing python.zip');
    const version = path.join(nodeDir, 'VERSION');
    if (!fs.existsSync(version) || !fs.readFileSync(version, 'utf8').trim()) problems.push('missing or empty VERSION');
    return problems;
}

/** electron-builder afterPack hook. */
async function afterPack(context) {
    const platform = context.electronPlatformName;
    const arch = ARCH_NAMES[context.arch] || String(context.arch);
    const resources = context.packager.getResourcesDir(context.appOutDir);
    const nodeDir = path.join(resources, 'node');
    const problems = checkBundle(nodeDir, { platform, arch });
    if (problems.length) {
        throw new Error(`Node bundle check failed for ${platform}-${arch} (${nodeDir}):\n  - ${problems.join('\n  - ')}`);
    }
    console.log(`  • Node bundle OK for ${platform}-${arch}: ${nodeDir}`);
    // macOS checks spelling itself; the others need the dictionaries (#411).
    const missing = platform === 'darwin' ? [] : checkDictionaries(path.join(resources, 'dictionaries'));
    if (missing.length) throw new Error(`The spelling dictionaries are not in the package (npm run bundle:dictionaries):\n  - ${missing.join('\n  - ')}`);
}

module.exports = afterPack;
module.exports.default = afterPack;
module.exports.afterPack = afterPack;
module.exports.checkBundle = checkBundle;
module.exports.binaryArch = binaryArch;
