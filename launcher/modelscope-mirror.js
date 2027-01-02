// =============================================================================
// FILE: launcher/modelscope-mirror.js
// PURPOSE:
//   The same file on ModelScope for a model found by model search on
//   Hugging Face (#313, part of #296). Used only by the main process, and only when
//   the person downloads from ModelScope: chose it as the preferred site,
//   clicked "Try ModelScope", or turned the automatic retry on. Opening a
//   model's file list never asks ModelScope.
//
//   mirrorOf(repo, file) reads the repository's file list from ModelScope
//   (the same repository name as on Hugging Face) and returns a download
//   URL at the file's ModelScope commit only if ModelScope publishes
//   exactly the Hugging Face file: the same name at the top of the
//   repository, the same size and the same SHA-256. Anything else throws
//   "ModelScope does not have this exact file". The caller still pins the
//   Hugging Face SHA-256, so the NODE refuses other content in any case.
//
//   makeFetchJson builds the only network function: https://www.modelscope.cn
//   only, no redirects, a 15 s time-out and a 2 MiB limit per answer
//   (site-fetch.js).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { makeSiteFetchJson, MAX_ANSWER_BYTES } = require('./site-fetch');
const hfSearch = require('./hf-search');

const HOST = 'www.modelscope.cn';

function makeFetchJson({ fetch = globalThis.fetch } = {}) {
    return makeSiteFetchJson({ host: HOST, siteName: 'ModelScope', fetch });
}

function validFile(file) {
    return !!file && typeof file === 'object' && (hfSearch.isOfferedFile(file.filename) || hfSearch.isPicturePart(file.filename))
        && typeof file.sha256 === 'string' && hfSearch.SHA256_RE.test(file.sha256)
        && Number.isSafeInteger(file.size_bytes) && file.size_bytes > 0;
}

async function mirrorOf(repo, file, { fetchJson }) {
    if (!hfSearch.validRepoId(repo)) throw new Error('invalid repository name');
    if (!validFile(file)) throw new Error('invalid file');
    const answer = await fetchJson(`https://${HOST}/api/v1/models/${repo}/repo/files?Revision=master&Recursive=true`);
    const list = answer && answer.Success === true && answer.Data && answer.Data.Files;
    if (!Array.isArray(list)) throw new Error(`ModelScope did not list ${repo}`);
    const same = list.find((f) => f && f.Type === 'blob' && f.Path === file.filename
        && f.Size === file.size_bytes && f.Sha256 === file.sha256
        && typeof f.Revision === 'string' && hfSearch.COMMIT_RE.test(f.Revision));
    if (!same) throw new Error(`ModelScope does not have this exact file (${file.filename} from ${repo})`);
    return {
        url: `https://${HOST}/models/${repo}/resolve/${same.Revision}/${encodeURIComponent(file.filename)}`,
        revision: same.Revision,
    };
}

module.exports = { mirrorOf, makeFetchJson, MAX_ANSWER_BYTES };
