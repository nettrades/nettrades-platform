#!/usr/bin/env node
// =============================================================================
// FILE: launcher/build-scripts/model-pins.js
// PURPOSE:
//   For the maintainer of the model catalogue (launcher/model-catalog.js and
//   the same table in scripts/download-model.sh). Not part of the Launcher.
//
//   node launcher/build-scripts/model-pins.js <repository> <file>
//     Prints what the catalogue needs for a new model: the commit on each
//     site, the SHA-256, the size and the licence. Stops if ModelScope does
//     not have exactly the file Hugging Face has.
//
//   node launcher/build-scripts/model-pins.js --check
//     Asks both sites about every model in the catalogue and fails if one
//     is no longer there with the pinned SHA-256 and size.
//
//   Before a model is added, also check that the engine the NODE carries
//   (node-runtime.lock.json) loads it, and that its licence allows
//   commercial use. Uses the network: huggingface.co and modelscope.cn.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const hfSearch = require('../hf-search');
const mirror = require('../modelscope-mirror');

/** What the catalogue needs for one file, the same on both sites, or an error. */
async function pins(repo, filename, { hf, ms }) {
    // For the maintainer a file for pictures is one like any other.
    const offered = (name) => hfSearch.isOfferedFile(name) || hfSearch.isPicturePart(name);
    const file = await hfSearch.pick(repo, filename, { fetchJson: hf, offered });
    const copy = await mirror.mirrorOf(repo, file, { fetchJson: ms });
    return { repo, file: filename, hf: new URL(file.url).pathname.split('/resolve/')[1].split('/')[0], ms: copy.revision,
        sha256: file.sha256, bytes: file.size_bytes, licence: file.licence };
}

/** Problems with one catalogue entry: [] when both sites still have the pinned file. */
async function check(entry, sites) {
    try {
        const bad = [];
        const { pictures } = entry;
        for (const f of [{ ...entry, file: entry.filename }, ...(pictures ? [pictures] : [])]) {
            const now = await pins(entry.repo, f.file, sites);
            if (now.sha256 !== f.sha256) bad.push(`${f.file}: the publisher's file has changed: SHA-256 ${now.sha256}`);
            if (now.bytes !== f.approx_size_bytes) bad.push(`${f.file}: the publisher's file has changed: ${now.bytes} bytes`);
        }
        return bad;
    } catch (e) {
        return [e.message];
    }
}

async function main(argv) {
    const sites = { hf: hfSearch.makeFetchJson(), ms: mirror.makeFetchJson() };
    if (argv[0] === '--check') {
        let failed = 0;
        for (const e of require('../model-catalog').CATALOG) {
            const bad = await check(e, sites);
            console.log(`${bad.length ? 'FAIL' : 'ok  '} ${e.id}${bad.map((b) => `\n     ${b}`).join('')}`);
            failed += bad.length ? 1 : 0;
        }
        return failed ? 1 : 0;
    }
    if (argv.length !== 2) {
        console.error('Usage: model-pins.js <repository> <file>   or   model-pins.js --check');
        return 2;
    }
    console.log(JSON.stringify(await pins(argv[0], argv[1], sites), null, 2));
    return 0;
}

if (require.main === module) {
    main(process.argv.slice(2)).then((code) => { process.exitCode = code; }, (e) => { console.error(`ERROR: ${e.message}`); process.exitCode = 1; });
}

module.exports = { pins, check };
