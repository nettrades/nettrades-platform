// =============================================================================
// FILE: launcher/build-scripts/fetch-dictionaries.js
// PURPOSE:
//   Puts the spelling dictionaries (#411) into launcher/resources/
//   dictionaries, from where they go into every package:
//
//     npm run bundle:dictionaries
//
//   They are part of each Electron release, and Electron only uses the ones
//   with the names of its own release. So they come from the release that
//   package-lock.json names. Electron's npm package, whose hash npm has
//   checked, has the SHA-256 of the archive (checksums.json): nothing to
//   update by hand here, and nothing else is accepted.
//
//   Nothing is downloaded when they are there already.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const { LANGUAGES, dictionaryOf } = require('../spelling');

const ROOT = path.join(__dirname, '..');
const FOLDER = path.join(ROOT, 'resources', 'dictionaries');
const ARCHIVE = 'hunspell_dictionaries.zip';

/** The files of a zip archive: a map from the name to a function that reads it. */
function unzip(archive) {
    const end = archive.lastIndexOf(Buffer.from('PK\x05\x06', 'latin1'));
    if (end < 0) throw new Error('this is no zip archive');
    const files = new Map();
    let at = archive.readUInt32LE(end + 16);
    for (let n = archive.readUInt16LE(end + 10); n > 0; n--) {
        const [method, size, nameLength, extra, comment, local] = [archive.readUInt16LE(at + 10), archive.readUInt32LE(at + 20),
            archive.readUInt16LE(at + 28), archive.readUInt16LE(at + 30), archive.readUInt16LE(at + 32), archive.readUInt32LE(at + 42)];
        files.set(archive.toString('utf8', at + 46, at + 46 + nameLength), () => {
            const start = local + 30 + archive.readUInt16LE(local + 26) + archive.readUInt16LE(local + 28);
            const data = archive.subarray(start, start + size);
            return method === 0 ? data : zlib.inflateRawSync(data);
        });
        at += 46 + nameLength + extra + comment;
    }
    return files;
}

async function download(url, tries = 3) {
    for (;;) {
        try {
            const answer = await fetch(url);
            if (!answer.ok) throw new Error(`${url} answered ${answer.status}`);
            return Buffer.from(await answer.arrayBuffer());
        } catch (e) {
            if (--tries < 1) throw e;
        }
    }
}

/** Writes the dictionaries of our languages, and only them, into the folder. */
function unpack(archive, folder, sha256) {
    const got = crypto.createHash('sha256').update(archive).digest('hex');
    if (got !== sha256) throw new Error(`${ARCHIVE} is not the file of this Electron release: its SHA-256 is ${got}, not ${sha256}`);
    const files = unzip(archive);
    const names = LANGUAGES.map((language) => {
        const name = dictionaryOf(language, [...files.keys()]);
        if (!name) throw new Error(`${ARCHIVE} has no dictionary for ${language.id}`);
        return name;
    });
    fs.rmSync(folder, { recursive: true, force: true });
    fs.mkdirSync(folder, { recursive: true });
    for (const name of names) fs.writeFileSync(path.join(folder, name), files.get(name)());
    fs.writeFileSync(path.join(folder, 'SOURCE'), `${sha256}\n`); // last: without it, they are fetched again
    return names;
}

/** What is wrong with the dictionaries in this folder; empty when they are all there. */
function checkDictionaries(folder) {
    const files = fs.existsSync(folder) ? fs.readdirSync(folder) : [];
    return LANGUAGES.filter((language) => {
        const name = dictionaryOf(language, files);
        return !name || fs.readFileSync(path.join(folder, name)).toString('latin1', 0, 4) !== 'BDic';
    }).map((language) => `no dictionary for ${language.id}`);
}

async function fetchDictionaries(folder = FOLDER) {
    const { version } = require('electron/package.json');
    const sha256 = require('electron/checksums.json')[ARCHIVE];
    const source = path.join(folder, 'SOURCE');
    if (fs.existsSync(source) && fs.readFileSync(source, 'utf8').trim() === sha256 && !checkDictionaries(folder).length) {
        console.log(`The spelling dictionaries of Electron ${version} are there already.`);
        return;
    }
    const archive = await download(`https://github.com/electron/electron/releases/download/v${version}/${ARCHIVE}`);
    console.log(`Spelling dictionaries of Electron ${version}: ${unpack(archive, folder, sha256).join(', ')}`);
}

if (require.main === module) fetchDictionaries().catch((e) => { console.error(`ERROR: ${e.message}`); process.exit(1); });

module.exports = { FOLDER, unzip, unpack, checkDictionaries, fetchDictionaries };
