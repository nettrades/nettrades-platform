'use strict';
// Helper scripts the Launcher runs with sudo (#191).
//
// A script run with administrator rights must not be one an ordinary user
// can change, or that user gains root through it. The Launcher therefore
// runs only helpers installed in HELPER_DIR (by scripts/phase-system.sh),
// and checks before each run that the file and every folder above it are
// owned by root, are not writable by group or others, and are not
// symbolic links. The repository checkout is never used: the user owns it.
//
// Longer term these actions move to the NODE daemon's service (ADR-047).

const realFs = require('node:fs');
const path = require('node:path');

const HELPER_DIR = '/opt/nettrades/libexec';
const HELPERS = ['wireguard-manager.sh'];

// Checks one path component. Returns an error message or null.
function checkEntry(fs, p, wantDir) {
    let st;
    try {
        st = fs.lstatSync(p);
    } catch (err) {
        if (err && err.code === 'ENOENT') return 'missing';
        return `cannot check ${p}: ${err && err.message}`;
    }
    if (st.isSymbolicLink()) return `${p} is a symbolic link`;
    if (wantDir ? !st.isDirectory() : !st.isFile()) {
        return `${p} is not a ${wantDir ? 'folder' : 'regular file'}`;
    }
    if (st.uid !== 0) return `${p} is not owned by root`;
    if ((st.mode & 0o022) !== 0) return `${p} is writable by users other than root`;
    return null;
}

// Returns { ok: true, path } for a helper that is safe to run with sudo,
// or { ok: false, error }.
function resolvePrivilegedHelper(name, opts = {}) {
    const fs = opts.fs || realFs;
    const dir = opts.dir || HELPER_DIR;
    const platform = opts.platform || process.platform;
    if (platform !== 'linux') {
        return { ok: false, error: 'This action is available on Linux only.' };
    }
    if (!HELPERS.includes(name)) {
        return { ok: false, error: `Unknown helper: ${name}` };
    }
    const file = path.join(dir, name);
    const fileErr = checkEntry(fs, file, false);
    if (fileErr === 'missing') {
        return {
            ok: false,
            error: `${name} is not installed in ${dir}. Re-run the Coordinator installer (scripts/phase-system.sh) to install it.`,
        };
    }
    if (fileErr) return { ok: false, error: `Refusing to run ${name} with administrator rights: ${fileErr}.` };
    // Every folder from the helper's own up to "/".
    for (let d = dir; ; d = path.dirname(d)) {
        const err = checkEntry(fs, d, true);
        if (err) {
            const why = err === 'missing' ? `${d} does not exist` : err;
            return { ok: false, error: `Refusing to run ${name} with administrator rights: ${why}.` };
        }
        if (d === path.dirname(d)) break;
    }
    return { ok: true, path: file };
}

module.exports = { resolvePrivilegedHelper, HELPER_DIR, HELPERS };
