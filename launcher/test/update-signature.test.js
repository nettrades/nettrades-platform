'use strict';
// Signed update metadata for Linux (issue #193): the Launcher installs an
// automatic update only when latest-linux.yml carries a valid Ed25519
// signature from the release key, and the downloaded file matches a hash
// in that signed file.

const test = require('node:test');
const assert = require('node:assert');
const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');

const sig = require('../update-signature');

const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519');
const PUB = publicKey.export({ type: 'spki', format: 'pem' });
const other = crypto.generateKeyPairSync('ed25519');

function sha512b64(buf) {
    return crypto.createHash('sha512').update(buf).digest('base64');
}

function metadata(version, fileSha) {
    return [
        `version: ${version}`,
        'files:',
        `  - url: NETTRADES-Launcher-${version}.AppImage`,
        `    sha512: ${fileSha}`,
        '    size: 1234',
        `path: NETTRADES-Launcher-${version}.AppImage`,
        `sha512: ${fileSha}`,
        "releaseDate: '2026-12-17T10:00:00.000Z'",
        'stagingPercentage: 10',
        '',
    ].join('\n');
}

function sign(text, key = privateKey) {
    return crypto.sign(null, Buffer.from(sig.signedText(text)), key).toString('base64') + '\n';
}

function setup(t, { version = '1.4.0', signWith = privateKey, tamper = null, body = 'new launcher' } = {}) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-upd-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const file = path.join(dir, `NETTRADES-Launcher-${version}.AppImage`);
    fs.writeFileSync(file, body);
    const yml = metadata(version, sha512b64(Buffer.from('new launcher')));
    const files = {
        [sig.metadataUrl(version, 'x64')]: tamper ? tamper(yml) : yml,
        [sig.metadataUrl(version, 'x64') + '.sig']: sign(yml, signWith),
    };
    const fetched = [];
    const fetchText = async (url) => {
        fetched.push(url);
        if (!(url in files)) throw new Error(`404 ${url}`);
        return files[url];
    };
    return { file, fetchText, fetched, version };
}

test('a correctly signed update whose file matches is accepted', async (t) => {
    const s = setup(t);
    const r = await sig.checkDownloadedUpdate({
        version: s.version, downloadedFile: s.file, arch: 'x64', publicKey: PUB, fetchText: s.fetchText,
    });
    assert.deepStrictEqual(r, { ok: true });
    // Only the release's own metadata and signature are fetched, over https.
    assert.deepStrictEqual(s.fetched, [
        'https://github.com/nettrades/nettrades-platform/releases/download/v1.4.0/latest-linux.yml',
        'https://github.com/nettrades/nettrades-platform/releases/download/v1.4.0/latest-linux.yml.sig',
    ]);
});

test('an update is refused when the metadata signature does not verify', async (t) => {
    const cases = {
        'signed with another key': setup(t, { signWith: other.privateKey }),
        'version changed after signing': setup(t, { tamper: (y) => y.replace('version: 1.4.0', 'version: 1.4.1') }),
        'a hash added after signing': setup(t, { tamper: (y) => y.replace('    size: 1234', `    size: 1234\n  - url: x.AppImage\n    sha512: ${sha512b64(Buffer.from('evil'))}`) }),
        'hash in metadata swapped': setup(t, { tamper: (y) => y.replaceAll(sha512b64(Buffer.from('new launcher')), sha512b64(Buffer.from('evil'))) }),
    };
    for (const [name, s] of Object.entries(cases)) {
        const r = await sig.checkDownloadedUpdate({
            version: s.version, downloadedFile: s.file, arch: 'x64', publicKey: PUB, fetchText: s.fetchText,
        });
        assert.strictEqual(r.ok, false, name);
        assert.match(r.reason, /signature/, name);
    }
});

test('the rollout percentage may change after signing (rollout.yml)', async (t) => {
    const s = setup(t, { tamper: (y) => y.replace('stagingPercentage: 10', 'stagingPercentage: 50') });
    const r = await sig.checkDownloadedUpdate({
        version: s.version, downloadedFile: s.file, arch: 'x64', publicKey: PUB, fetchText: s.fetchText,
    });
    assert.deepStrictEqual(r, { ok: true });
});

test('signedText: the version and the sorted hashes, nothing else', () => {
    const text = sig.signedText(metadata('2.0.1', 'bbb=') + '  - url: b\n    sha512: "aaa="\n');
    assert.strictEqual(text, 'nettrades-linux-update-v1\nversion: 2.0.1\nsha512: aaa=\nsha512: bbb=\n');
    assert.throws(() => sig.signedText('files: []\n'), /version/);
    assert.throws(() => sig.signedText('version: 1.0.0\n'), /sha512/);
});

test('an update is refused when the downloaded file is not the signed one', async (t) => {
    const s = setup(t, { body: 'something else' });
    const r = await sig.checkDownloadedUpdate({
        version: s.version, downloadedFile: s.file, arch: 'x64', publicKey: PUB, fetchText: s.fetchText,
    });
    assert.strictEqual(r.ok, false);
    assert.match(r.reason, /does not match/);
});

test('an update is refused when the signed metadata is for another version', async (t) => {
    // Correctly signed metadata for 1.4.0, served where 1.3.9's should be:
    // an old signed file cannot stand in for a different release.
    const s = setup(t, { version: '1.4.0' });
    const r = await sig.checkDownloadedUpdate({
        version: '1.3.9', downloadedFile: s.file, arch: 'x64', publicKey: PUB,
        fetchText: async (url) => s.fetchText(url.replace('v1.3.9', 'v1.4.0')),
    });
    assert.strictEqual(r.ok, false);
    assert.match(r.reason, /version/);
});

test('missing signature, missing key or a fetch error means no install', async (t) => {
    const s = setup(t);
    const noSig = async (url) => {
        if (url.endsWith('.sig')) throw new Error('404');
        return s.fetchText(url);
    };
    for (const args of [
        { fetchText: noSig, publicKey: PUB },
        { fetchText: s.fetchText, publicKey: '' },
        { fetchText: async () => { throw new Error('offline'); }, publicKey: PUB },
    ]) {
        const r = await sig.checkDownloadedUpdate({ version: s.version, downloadedFile: s.file, arch: 'x64', ...args });
        assert.strictEqual(r.ok, false);
    }
});

test('versions and architectures are checked before building a URL', () => {
    assert.strictEqual(sig.metadataUrl('1.4.0', 'arm64'),
        'https://github.com/nettrades/nettrades-platform/releases/download/v1.4.0/latest-linux-arm64.yml');
    for (const bad of ['../x', '1.4.0/../../x', '', '1.4.0?x', 'v1.4.0']) {
        assert.throws(() => sig.metadataUrl(bad, 'x64'), bad);
    }
    assert.throws(() => sig.metadataUrl('1.4.0', 'mips'));
});

test('parseUpdateInfo reads the fields electron-builder writes', () => {
    const info = sig.parseUpdateInfo(metadata('2.0.1', 'abc+/='));
    assert.strictEqual(info.version, '2.0.1');
    assert.deepStrictEqual(info.sha512s, ['abc+/=']);
});

test('the Launcher wires the check in before an update may install', () => {
    const mainSrc = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
    const start = mainSrc.indexOf("autoUpdater.on('update-downloaded'");
    const body = mainSrc.slice(start, mainSrc.indexOf('\n    });\n', start));
    assert.match(body, /checkDownloadedUpdate\(/);
    // On Linux nothing installs on quit until the check has passed.
    assert.match(mainSrc, /autoUpdater\.autoInstallOnAppQuit = process\.platform !== 'linux'/);
    const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
    for (const f of ['update-signature.js', 'update-signing-key.js']) {
        assert.ok(pkg.build.files.includes(f), `${f} must be packaged`);
    }
});

test('Linux auto-update stays off until a release key is built in', () => {
    const updater = require('../updater');
    const r = updater.updateSupport({
        isPackaged: true, platform: 'linux', env: { APPIMAGE: '/a.AppImage' }, resourcesPath: '/nowhere',
        readFile: () => { throw new Error('none'); }, signingKey: '',
    });
    assert.strictEqual(r.enabled, false);
    assert.match(r.reason, /signing key/);
    const on = updater.updateSupport({
        isPackaged: true, platform: 'linux', env: { APPIMAGE: '/a.AppImage' }, resourcesPath: '/nowhere',
        readFile: () => { throw new Error('none'); }, signingKey: PUB,
    });
    assert.strictEqual(on.enabled, true);
});
