// =============================================================================
// FILE: launcher/update-signature.js
// PURPOSE:
//   Check a downloaded Linux update against signed release metadata before
//   it may install (issue #193).
//
//   electron-updater checks the AppImage it downloads against the SHA-512
//   in latest-linux.yml, but that file comes from the same release as the
//   AppImage: whoever can change one can change both. So each release's
//   latest-linux.yml (latest-linux-arm64.yml on arm64) is also signed with
//   an Ed25519 key that is kept outside the build system, by a maintainer,
//   before the draft release is published (scripts/sign-update-metadata.sh).
//   The public key is built into the Launcher (update-signing-key.js).
//
//   What is signed is signedText(yml): a fixed first line, the version and
//   the sorted SHA-512 hashes in the yml, one per line. Those are what make
//   an update safe to install. Everything else may change after signing:
//   in particular rollout.yml raises stagingPercentage on the published
//   release over several days, and that must not need a new signature.
//
//   checkDownloadedUpdate():
//     1. fetches latest-linux.yml and latest-linux.yml.sig of the release
//        for that version, over https, from GitHub;
//     2. verifies the signature over signedText(yml);
//     3. checks the signed version is the one downloaded;
//     4. checks the downloaded file's SHA-512 is one of the signed hashes.
//   Anything else (no key, no signature, a network error) means no install.
//
//   Windows and macOS keep their code-signing checks; this is Linux only.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// =============================================================================
'use strict';

const crypto = require('crypto');
const fs = require('fs');

const RELEASES = 'https://github.com/nettrades/nettrades-platform/releases/download';
const VERSION_RE = /^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/;
// Largest metadata or signature file accepted.
const MAX_TEXT = 64 * 1024;

/** The URL of the release metadata for version on arch (x64 or arm64). */
function metadataUrl(version, arch) {
    if (typeof version !== 'string' || !VERSION_RE.test(version)) {
        throw new Error(`not a release version: ${String(version).slice(0, 40)}`);
    }
    const suffix = { x64: '', arm64: '-arm64' }[arch];
    if (suffix === undefined) throw new Error(`no Linux updates for ${arch}`);
    return `${RELEASES}/v${version}/latest-linux${suffix}.yml`;
}

/**
 * The fields of an electron-builder update file this check needs: the
 * version and every sha512 in it. Only top-level `version:` and the
 * `sha512:` lines (top level and in `files:`) are read; the file is signed,
 * so nothing else in it needs trusting.
 */
function parseUpdateInfo(text) {
    let version = null;
    const sha512s = [];
    for (const raw of String(text).split('\n')) {
        const line = raw.replace(/\r$/, '');
        const v = line.match(/^version:\s*['"]?([^'"\s]+)['"]?\s*$/);
        if (v) version = v[1];
        const h = line.match(/^\s*(?:-\s+)?sha512:\s*['"]?([A-Za-z0-9+/=]+)['"]?\s*$/);
        if (h && !sha512s.includes(h[1])) sha512s.push(h[1]);
    }
    return { version, sha512s };
}

const SIGNED_HEADER = 'nettrades-linux-update-v1';

/**
 * The text the release key signs for an update file: the header, the
 * version, then each distinct sha512 in byte order. The same text is made by
 * scripts/sign-update-metadata.sh. Throws if the yml has no version or no
 * hash.
 */
function signedText(yml) {
    const info = parseUpdateInfo(yml);
    if (!info.version) throw new Error('the update metadata has no version');
    if (info.sha512s.length === 0) throw new Error('the update metadata has no sha512');
    const hashes = [...info.sha512s].sort();
    return `${SIGNED_HEADER}\nversion: ${info.version}\n${hashes.map((h) => `sha512: ${h}\n`).join('')}`;
}

/** True when sigText (base64) is a valid Ed25519 signature of data. */
function verifySignature(data, sigText, publicKeyPem) {
    try {
        const signature = Buffer.from(String(sigText).trim(), 'base64');
        if (signature.length !== 64) return false;
        const key = crypto.createPublicKey(publicKeyPem);
        if (key.asymmetricKeyType !== 'ed25519') return false;
        return crypto.verify(null, Buffer.from(data), key, signature);
    } catch (_) {
        return false;
    }
}

function sha512File(file) {
    return new Promise((resolve, reject) => {
        const h = crypto.createHash('sha512');
        fs.createReadStream(file)
            .on('error', reject)
            .on('data', (b) => h.update(b))
            .on('end', () => resolve(h.digest('base64')));
    });
}

/**
 * Fetch text over https with a size limit (the default fetchText). Uses the
 * global fetch (Electron's main process has one); redirects to GitHub's
 * download host are followed by fetch itself.
 */
async function httpsText(url) {
    if (!url.startsWith('https://')) throw new Error('https only');
    const r = await fetch(url, { redirect: 'follow' });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const text = await r.text();
    if (text.length > MAX_TEXT) throw new Error('response too large');
    return text;
}

/**
 * Returns { ok: true } when downloadedFile may install, otherwise
 * { ok: false, reason }.
 */
async function checkDownloadedUpdate({ version, downloadedFile, arch = process.arch, publicKey, fetchText = httpsText }) {
    const no = (reason) => ({ ok: false, reason });
    if (!publicKey) return no('no update signing key is built into this Launcher');
    let url;
    try {
        url = metadataUrl(version, arch);
    } catch (e) {
        return no(e.message);
    }
    let yml;
    let sigText;
    try {
        yml = await fetchText(url);
        sigText = await fetchText(`${url}.sig`);
    } catch (e) {
        return no(`could not fetch the signed update metadata: ${e.message}`);
    }
    let signed;
    try {
        signed = signedText(yml);
    } catch (e) {
        return no(e.message);
    }
    if (!verifySignature(signed, sigText, publicKey)) {
        return no('the update metadata signature does not verify');
    }
    const info = parseUpdateInfo(yml);
    if (info.version !== version) {
        return no(`the signed metadata is for version ${info.version}, not ${version}`);
    }
    let got;
    try {
        got = await sha512File(downloadedFile);
    } catch (e) {
        return no(`cannot read the downloaded update: ${e.message}`);
    }
    if (!info.sha512s.includes(got)) {
        return no('the downloaded file does not match the signed metadata');
    }
    return { ok: true };
}

module.exports = { checkDownloadedUpdate, metadataUrl, parseUpdateInfo, signedText, verifySignature };
