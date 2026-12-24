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
//   are public and need no account or token: Hugging Face (the unsloth
//   repositories) and the ModelScope mirror that scripts/download-model.sh
//   uses for the Docker stack. The user picks one.
//
//   sha256 / size_bytes: from the Hugging Face Git LFS pointer of the file
//   (https://huggingface.co/<repo>/raw/main/<file>), read 2026-12-15. The
//   same digest is enforced for every source, so a mirror serving a
//   different file fails with "sha256 mismatch" instead of being kept.
//   When sha256 is null, the Launcher asks the user to confirm an
//   unverified download in a native dialog before it sets allow_unverified.
//   To check a file you already have:
//     sha256sum DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf      (Linux)
//     shasum -a 256 <file>                                     (macOS)
//     Get-FileHash -Algorithm SHA256 <file>                    (Windows)
//   and cross-check it with the file page on ModelScope or Hugging Face.
//
//   approx_size_bytes: used for the VRAM badge before the model is
//   downloaded (issue #28); the exact size when it is known. After download
//   the real size from the daemon is used instead.
//
//   docker: the same model for the Docker stack, as
//   scripts/download-model.sh --model <model> --format <format> names it.
//   The test checks these names against the script.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const GiB = 1024 * 1024 * 1024;

const DEEPSEEK = [
    Object.freeze({
        id: 'deepseek-r1-distill-qwen-1.5b-q4_k_m',
        name: 'DeepSeek-R1-Distill-Qwen-1.5B',
        quant: 'Q4_K_M',
        filename: 'DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf',
        sources: Object.freeze([
            Object.freeze({ id: 'huggingface', label: 'Hugging Face',
                url: 'https://huggingface.co/unsloth/DeepSeek-R1-Distill-Qwen-1.5B-GGUF/resolve/main/DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf' }),
            Object.freeze({ id: 'modelscope', label: 'ModelScope',
                url: 'https://www.modelscope.cn/models/unsloth/DeepSeek-R1-Distill-Qwen-1.5B-GGUF/resolve/master/DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf' }),
        ]),
        sha256: 'f3bdf9cf31dee4b57ae4e455a1cb0d01b5c2c1b50d72d3112141c195506c2840',
        approx_size_bytes: 1117321312,
        docker: Object.freeze({ model: 'deepseek-1.5b', format: 'gguf' }),
    }),
    Object.freeze({
        id: 'deepseek-r1-distill-qwen-7b-q4_k_m',
        name: 'DeepSeek-R1-Distill-Qwen-7B',
        quant: 'Q4_K_M',
        filename: 'DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf',
        sources: Object.freeze([
            Object.freeze({ id: 'huggingface', label: 'Hugging Face',
                url: 'https://huggingface.co/unsloth/DeepSeek-R1-Distill-Qwen-7B-GGUF/resolve/main/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf' }),
            Object.freeze({ id: 'modelscope', label: 'ModelScope',
                url: 'https://www.modelscope.cn/models/unsloth/DeepSeek-R1-Distill-Qwen-7B-GGUF/resolve/master/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf' }),
        ]),
        sha256: '78272d8d32084548bd450394a560eb2d70de8232ab96a725769b1f9171235c1c',
        approx_size_bytes: 4683073248,
        docker: Object.freeze({ model: 'deepseek-7b', format: 'gguf' }),
    }),
];

// The recommended family (#302): Qwen3 at Q4_K_M from the unsloth GGUF
// repositories, Apache-2.0 (commercial use allowed). The first-run welcome
// (first-run.js) recommends the largest of these that fits this computer;
// only entries with recommended: true and a pinned sha256 are ever
// recommended. sha256 / size_bytes from the Hugging Face Git LFS pointers,
// read 2026-12-23. docker: the same model in scripts/download-model.sh.
const QWEN3 = [
    ['0.6B', 'ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a', 396705472],
    ['1.7B', 'b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897', 1107409472],
    ['4B', 'f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a', 2497281312],
    ['8B', '120307ba529eb2439d6c430d94104dabd578497bc7bfe7e322b5d9933b449bd4', 5027784512],
    ['14B', '5eaa0870bd81ed3b58a630a271234cfa604e43ffb3a19cd68e54a80dd9d52a66', 9001753984],
    ['32B', '8df67573b2c23484e02ec7af295e39bed7ee774f3771d5fda2978265b59370e7', 19762150048],
].map(([size, sha256, bytes]) => {
    const filename = `Qwen3-${size}-Q4_K_M.gguf`;
    return Object.freeze({
        id: `qwen3-${size.toLowerCase()}-q4_k_m`,
        name: `Qwen3-${size}`,
        quant: 'Q4_K_M',
        filename,
        sources: Object.freeze([
            Object.freeze({ id: 'huggingface', label: 'Hugging Face',
                url: `https://huggingface.co/unsloth/Qwen3-${size}-GGUF/resolve/main/${filename}` }),
            Object.freeze({ id: 'modelscope', label: 'ModelScope',
                url: `https://www.modelscope.cn/models/unsloth/Qwen3-${size}-GGUF/resolve/master/${filename}` }),
        ]),
        sha256,
        approx_size_bytes: bytes,
        licence: 'Apache-2.0',
        recommended: true,
        docker: Object.freeze({ model: `qwen3-${size.toLowerCase()}`, format: 'gguf' }),
    });
});

const CATALOG = Object.freeze([...DEEPSEEK, ...QWEN3]);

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

module.exports = { CATALOG, DOCKER_ONLY, byId, sourceOf };
