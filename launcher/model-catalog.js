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
//   docker: the same model for the Docker stack, as
//   scripts/download-model.sh --model <model> --format <format> names it.
//   The tests ask the script for each of them.
//
//   To add a model:
//     1. its licence must allow commercial use, and one .gguf file must
//        hold the whole model;
//     2. node build-scripts/model-pins.js <repository> <file>
//     3. load it with the engine in node-runtime.lock.json, and ask it
//        something;
//     4. add it here and in the table in scripts/download-model.sh, and,
//        when it is recommended, in docs/user/getting-started.md.
//   node build-scripts/model-pins.js --check asks both sites about every
//   model here.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { quantOf } = require('./hf-search');

const GiB = 1024 * 1024 * 1024;

const ALIBABA = 'Alibaba Cloud (China)';
const GOOGLE = 'Google (United States)';
const META = 'Meta (United States)';
const NANBEIGE = 'Nanbeige Lab (China)';

function model({ repo, commits, filename, docker, licence = 'Apache-2.0', ...rest }) {
    const [hf, ms] = commits;
    return Object.freeze({
        ...rest,
        repo,
        filename,
        licence,
        sources: Object.freeze([
            Object.freeze({ id: 'huggingface', label: 'Hugging Face',
                url: `https://huggingface.co/${repo}/resolve/${hf}/${filename}` }),
            Object.freeze({ id: 'modelscope', label: 'ModelScope',
                url: `https://www.modelscope.cn/models/${repo}/resolve/${ms}/${filename}` }),
        ]),
        docker: Object.freeze({ model: docker, format: 'gguf' }),
    });
}

// From the simplest to the best: the first-run welcome (first-run.js)
// recommends the last one that suits the computer. Only models with
// recommended: true and a pinned sha256 are ever recommended.
const CATALOG = Object.freeze([
    model({
        id: 'qwen3.5-0.8b-q4_k_m', name: 'Qwen3.5 0.8B', quant: 'Q4_K_M', maker: ALIBABA, recommended: true,
        about: 'For computers with very little memory. Short, simple answers, and often wrong about facts.',
        repo: 'unsloth/Qwen3.5-0.8B-GGUF', filename: 'Qwen3.5-0.8B-Q4_K_M.gguf',
        commits: ['6ab461498e2023f6e3c1baea90a8f0fe38ab64d0', '88467eb7c8e3b6e7894c794f373050d4dbc6ae8a'],
        sha256: 'bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517', approx_size_bytes: 532517120,
        docker: 'qwen3.5-0.8b',
    }),
    model({
        id: 'qwen3.5-2b-q4_k_m', name: 'Qwen3.5 2B', quant: 'Q4_K_M', maker: ALIBABA, recommended: true,
        about: 'Small and quick, for older computers. Good for short questions.',
        repo: 'unsloth/Qwen3.5-2B-GGUF', filename: 'Qwen3.5-2B-Q4_K_M.gguf',
        commits: ['f6d5376be1edb4d416d56da11e5397a961aca8ae', '90057e31161eb95cc0bc1413c4f53b44de9b49c8'],
        sha256: 'aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223', approx_size_bytes: 1280835840,
        docker: 'qwen3.5-2b',
    }),
    model({
        id: 'qwen3.5-4b-q4_k_m', name: 'Qwen3.5 4B', quant: 'Q4_K_M', maker: ALIBABA, recommended: true,
        about: 'A good all-round model for smaller computers.',
        repo: 'unsloth/Qwen3.5-4B-GGUF', filename: 'Qwen3.5-4B-Q4_K_M.gguf',
        commits: ['e87f176479d0855a907a41277aca2f8ee7a09523', '167b4afc359863325cb4164418c715421b4e9118'],
        sha256: '00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4', approx_size_bytes: 2740937888,
        docker: 'qwen3.5-4b',
    }),
    model({
        id: 'gemma-4-e4b-it-qat-q4_0', name: 'Gemma 4 E4B', quant: 'Q4_0 QAT', maker: GOOGLE, recommended: true,
        about: 'Quick on ordinary laptops, and works in more than 35 languages.',
        repo: 'google/gemma-4-E4B-it-qat-q4_0-gguf', filename: 'gemma-4-E4B_q4_0-it.gguf',
        commits: ['4b4a2c1d584be7264f87aac328a1bc739ce81b6c', '951f984cd19bb29dd003b7a823b6e9ea0f402680'],
        sha256: '676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee', approx_size_bytes: 5154941280,
        table_bytes: 2312110080,
        docker: 'gemma-4-e4b',
    }),
    model({
        id: 'qwen3.5-9b-q4_k_m', name: 'Qwen3.5 9B', quant: 'Q4_K_M', maker: ALIBABA, recommended: true,
        about: 'Clearly stronger answers than the small models, and still quick.',
        repo: 'unsloth/Qwen3.5-9B-GGUF', filename: 'Qwen3.5-9B-Q4_K_M.gguf',
        commits: ['3885219b6810b007914f3a7950a8d1b469d598a5', 'ae90f0d1c1be2b9250b0ef68265615f6fe3c777b'],
        sha256: '03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8', approx_size_bytes: 5680522464,
        docker: 'qwen3.5-9b',
    }),
    model({
        id: 'gemma-4-12b-it-qat-q4_0', name: 'Gemma 4 12B', quant: 'Q4_0 QAT', maker: GOOGLE, recommended: true,
        about: 'A strong all-round model in many languages.',
        repo: 'google/gemma-4-12B-it-qat-q4_0-gguf', filename: 'gemma-4-12b-it-qat-q4_0.gguf',
        commits: ['29d097773436b69ff9feafd636ab4cf873786537', 'caefce2fdf0f1ec67d46e4513db200c035cf07e3'],
        sha256: '93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b', approx_size_bytes: 6975879296,
        docker: 'gemma-4-12b',
    }),
    model({
        id: 'gemma-4-26b-a4b-it-qat-q4_0', name: 'Gemma 4 26B A4B', quant: 'Q4_0 QAT', maker: GOOGLE, recommended: true,
        about: 'A large model that answers as quickly as a small one.',
        repo: 'google/gemma-4-26B-A4B-it-qat-q4_0-gguf', filename: 'gemma-4-26B_q4_0-it.gguf',
        commits: ['d1c082be9cf3c8a514acf63b8761f4b41935842e', '904db1ffcd7df46c475c578badfe14a2740bfc16'],
        sha256: '3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d', approx_size_bytes: 14439363584,
        read_bytes: 2380056448,
        docker: 'gemma-4-26b',
    }),
    model({
        id: 'qwen4-35b-a3b-q4_k_m', name: 'Qwen4 35B A3B', quant: 'Q4_K_M', maker: ALIBABA, recommended: true,
        about: 'Very capable and quick, but it needs a lot of memory.',
        repo: 'lmstudio-community/Qwen4-35B-A3B-GGUF', filename: 'Qwen4-35B-A3B-Q4_K_M.gguf',
        commits: ['bfb8d610311d828f233e15a756c7e99210ec1bf2', 'e4276c2537d0c9cc3c706f09a389414845268b19'],
        sha256: 'f471cd0986419792f35f7f8459f710490375c91eec7960a3a72bbde8fd50b88b', approx_size_bytes: 36078191840,
        read_bytes: 2300904192, table_bytes: 14080315392,
        docker: 'qwen4-35b',
    }),
    model({
        id: 'muse-glimmer-1.5-30b-int4', name: 'Muse Glimmer 1.5 30B', quant: 'Q4_K QAT', maker: META, recommended: true,
        about: 'The strongest model here at using tools and writing code.',
        repo: 'meta-models/Muse-Glimmer-1.5-30B-GGUF', filename: 'Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf',
        commits: ['916bf4e6737f6e99751310a7d4c569f21da516aa', '0bbb15e57d04ab2901f50abc9e98e920c99ce9e7'],
        sha256: 'ded20b3bb3e98b9872a53e6e4c59b4b2e4c77d793c9559ac5c534d415addeb91', approx_size_bytes: 15686273440,
        docker: 'muse-glimmer-30b',
    }),
    model({
        id: 'nanbeige4.3-3b-q4_k_m', name: 'Nanbeige4.3 3B', quant: 'Q4_K_M', maker: NANBEIGE, recommended: false,
        about: 'Very good at tools and office tasks for its size. English and Chinese only, and slow without a graphics card.',
        repo: 'Nanbeige/Nanbeige4.3-3B-GGUF', filename: 'Nanbeige4.3-3B-Q4_K_M.gguf',
        commits: ['fe50591c889c2beeb957f0bc39a9bec23783846f', '58c4ceb2193578bd85c3952634db135a7c9dad71'],
        sha256: '13e6af49c47760a4f05cb438ca6d0828ff351f937e9f3fd78ae87a54b23c67d8', approx_size_bytes: 2793675360,
        read_bytes: 4323354624,
        docker: 'nanbeige-3b',
    }),
]);

// Docker-only entries: formats the Node's llama-server cannot run (vLLM's
// Hugging Face directory format). Offered only for the Docker stack.
const DOCKER_ONLY = Object.freeze([
    Object.freeze({ id: 'deepseek-r1-distill-qwen-7b-hf', name: 'DeepSeek-R1-Distill-Qwen-7B (HF, vLLM)',
        approx_size_bytes: Math.round(14.19 * GiB), docker: Object.freeze({ model: 'deepseek-7b', format: 'hf' }) }),
]);

function byId(id) {
    return CATALOG.find((e) => e.id === id) || null;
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
    return CATALOG.find((e) => e.filename === filename && (sha256 === undefined || e.sha256 === sha256)) || null;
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
