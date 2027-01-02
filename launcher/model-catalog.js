// =============================================================================
// FILE: launcher/model-catalog.js
// PURPOSE:
//   The models the Launcher offers for download to this computer's Node.
//   The renderer never sends a URL: it sends a catalogue id, and the main
//   process looks up the URL, file name and SHA-256 here, then asks the Node
//   daemon (POST /v1/models/download) to fetch it. The daemon enforces https,
//   blocks private/loopback targets, writes <name>.part and renames it only
//   when complete (and only when the SHA-256 matches, if one is pinned).
//
//   The models themselves are in model-catalog.json. The NODE program on a
//   computer without a screen reads the same file ("nettrades-node get").
//
//   sources: where the file can be fetched, one Download button each. Both
//   are public and need no account or token: Hugging Face, and the same
//   repository on ModelScope. The user picks one. The URLs name a commit,
//   not "main", so a file the publisher uploads again later does not break
//   the download of the one that is pinned here.
//
//   sha256 / approx_size_bytes: read from both sites by
//   build-scripts/model-pins.js. The same digest is enforced for every
//   source, so a site serving a different file fails with "sha256 mismatch"
//   instead of being kept. If sha256 is ever null, the Launcher asks the
//   user to confirm an unverified download in a native dialog before it
//   sets allow_unverified. After a download the real size from the daemon
//   is used instead.
//
//   maker, licence, about: shown with the model. The maker is who trained
//   it, with the company's country; the publisher of the file is in repo.
//   about says what the model is good at. Whether it runs on this computer
//   is not in it: model-fit.js says that for each computer.
//
//   How fast a model answers, and where it fits (model-fit.js):
//     read_bytes   the weights read for each word of an answer, when that
//                  is not the whole file. A mixture of experts reads a
//                  small part, a looped model reads its layers again.
//     table_bytes  a lookup table inside the file that the engine keeps in
//                  ordinary memory, never on the graphics card.
//
//   pictures: the second file with which the model can look at pictures, its
//   "projector" (#933): { filename, sha256, size_bytes }, in the same repository
//   and commit. It is downloaded like a model, under the id "<id>:pictures", and
//   kept as mmproj-<file of the model>, where the NODE looks for it. It is in
//   no list of models.
//
//   docker: the same model for the Docker stack, as
//   scripts/download-model.sh --model <model> --format <format> names it.
//   The tests ask the script for each of them.
//
//   To add a model:
//     1. its licence must allow commercial use, and one .gguf file must
//        hold the whole model;
//     2. node build-scripts/model-pins.js <repository> <file>, and the same for
//        its projector (mmproj-….gguf), when it has one;
//     3. load it with the engine in node-runtime.lock.json, and ask it
//        something;
//     4. add it to model-catalog.json and to the table in scripts/download-model.sh, and,
//        when it is recommended, in docs/user/getting-started.md.
//   node build-scripts/model-pins.js --check asks both sites about every
//   model here.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { quantOf } = require('./hf-search');

const GiB = 1024 * 1024 * 1024;

function model({ repo, commits, filename, docker, pictures, ...rest }) {
    const from = (file) => Object.freeze([
        Object.freeze({ id: 'huggingface', label: 'Hugging Face',
            url: `https://huggingface.co/${repo}/resolve/${commits.huggingface}/${file}` }),
        Object.freeze({ id: 'modelscope', label: 'ModelScope',
            url: `https://www.modelscope.cn/models/${repo}/resolve/${commits.modelscope}/${file}` }),
    ]);
    return Object.freeze({
        ...rest,
        repo,
        filename,
        sources: from(filename),
        pictures: pictures ? Object.freeze({
            id: `${rest.id}:pictures`, name: `${rest.name}, for pictures`, filename: `mmproj-${filename}`, file: pictures.filename,
            sha256: pictures.sha256, approx_size_bytes: pictures.size_bytes, sources: from(pictures.filename),
        }) : null,
        docker: Object.freeze({ model: docker, format: 'gguf' }),
    });
}

// From the simplest to the best: the first-run welcome (first-run.js)
// recommends the last one that suits the computer. Only models with
// recommended: true and a pinned sha256 are ever recommended.
const CATALOG = Object.freeze(require('./model-catalog.json').map(model));

// The files for pictures. They are found by their id and their name, so that they
// can be downloaded, and are never offered as models.
const PARTS = Object.freeze(CATALOG.map((e) => e.pictures).filter(Boolean));

// Docker-only entries: formats the Node's llama-server cannot run (vLLM's
// Hugging Face directory format). Offered only for the Docker stack.
const DOCKER_ONLY = Object.freeze([
    Object.freeze({ id: 'deepseek-r1-distill-qwen-7b-hf', name: 'DeepSeek-R1-Distill-Qwen-7B (HF, vLLM)',
        approx_size_bytes: Math.round(14.19 * GiB), docker: Object.freeze({ model: 'deepseek-7b', format: 'hf' }) }),
]);

function byId(id) {
    return [...CATALOG, ...PARTS].find((e) => e.id === id) || null;
}

/** The source `sourceId` of entry `id`, or null. Both come from the renderer. */
function sourceOf(id, sourceId) {
    const e = byId(id);
    return (e && typeof sourceId === 'string' && e.sources.find((s) => s.id === sourceId)) || null;
}

/**
 * The entry a file belongs to, or null. With a sha256, only when the file has
 * the content that is pinned here.
 */
function byFile(filename, sha256) {
    return [...CATALOG, ...PARTS].find((e) => e.filename === filename && (sha256 === undefined || e.sha256 === sha256)) || null;
}

/**
 * The name a person knows a model by: ours for a file of the catalogue, else
 * what the file name says without its version, "Llama 3.2 3B Instruct" for
 * Llama-3.2-3B-Instruct-Q4_K_M.gguf.
 */
function nameOf(filename) {
    const e = byFile(filename);
    if (e) return e.name;
    const plain = String(filename).replace(/\.gguf$/i, '');
    const quant = quantOf(filename);
    const name = (quant ? plain.slice(0, -quant.length) : plain).replace(/[-_. ]+$/, '').replace(/-UD$/i, '');
    return name.replace(/[-_]+/g, ' ').trim() || plain;
}

module.exports = { CATALOG, DOCKER_ONLY, byId, byFile, sourceOf, nameOf };
