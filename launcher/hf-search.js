// =============================================================================
// FILE: launcher/hf-search.js
// PURPOSE:
//   Model search on Hugging Face for the Models screen (#308, part of #296),
//   used only by the main process. The page sends search words, a
//   repository name and a file name; never a URL, a size or a checksum.
//
//   search(words)       GGUF repositories, most downloaded first, with
//                       downloads, likes and licence. Gated and private
//                       repositories are left out (they need an account).
//   files(repo)         the repository's single-file GGUF models, each with
//                       its size and SHA-256 from Hugging Face's Git LFS
//                       metadata, and a download URL at the repository's
//                       commit (not "main"), so the file can't change
//                       between listing and download.
//   pick(repo, file)    one file from a listing fetched here and now; the
//                       main process downloads only what pick returns, with
//                       its SHA-256 pinned, so the daemon refuses any other
//                       content.
//
//   Not offered in this phase: split models (-00001-of-00002.gguf) and
//   vision projectors (mmproj), which the NODE's engine can't load from one
//   file name.
//
//   makeFetchJson builds the only network function: https://huggingface.co
//   only, no redirects, a 15 s time-out and a 2 MiB limit per answer.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const HOST = 'huggingface.co';
const MAX_ANSWER_BYTES = 2 * 1024 * 1024;
const TIMEOUT_MS = 15000;
const SEARCH_LIMIT = 30;
const EXPAND = ['downloads', 'likes', 'tags', 'gated', 'private'].map((f) => `&expand%5B%5D=${f}`).join('');

// Same rule as the daemon (nettrades-netsvc/internal/engine modelNameRE).
const NODE_MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.[gG][gG][uU][fF]$/;
const REPO_PART = '[A-Za-z0-9][A-Za-z0-9._-]{0,95}';
const REPO_RE = new RegExp(`^${REPO_PART}/${REPO_PART}$`);
const SPLIT_RE = /-\d{5}-of-\d{5}\.gguf$/i;
const QUANT_RE = /(?:^|[-_.])(IQ\d+_[A-Z]+|Q\d+_K(?:_[SMLX]+)?|Q\d+_\d|BF16|F16|F32)$/i;
const COMMIT_RE = /^[0-9a-f]{40}$/;
const SHA256_RE = /^[0-9a-f]{64}$/;

const validRepoId = (id) => typeof id === 'string' && REPO_RE.test(id);

function isOfferedFile(name) {
    return typeof name === 'string' && NODE_MODEL_RE.test(name) && !SPLIT_RE.test(name) && !/mmproj/i.test(name);
}

function quantOf(filename) {
    const m = String(filename).replace(/\.gguf$/i, '').match(QUANT_RE);
    return m ? m[1].toUpperCase() : null;
}

function licenceOf(meta) {
    const card = meta && meta.cardData && typeof meta.cardData.license === 'string' ? meta.cardData.license : null;
    if (card) return card;
    const tag = (meta && Array.isArray(meta.tags) ? meta.tags : []).find((t) => typeof t === 'string' && t.startsWith('license:'));
    return tag ? tag.slice('license:'.length) : null;
}

const isOpen = (meta) => meta && meta.gated === false && meta.private !== true;

/** The only network function: https://huggingface.co, no redirects, time-out, size limit. */
function makeFetchJson({ fetch = globalThis.fetch } = {}) {
    return async function fetchJson(url) {
        let u;
        try { u = new URL(url); } catch (_) { throw new Error('only https://huggingface.co may be asked'); }
        if (u.protocol !== 'https:' || u.hostname !== HOST || u.port !== '' || u.username || u.password) {
            throw new Error('only https://huggingface.co may be asked');
        }
        const res = await fetch(u.href, { redirect: 'error', signal: AbortSignal.timeout(TIMEOUT_MS), headers: { accept: 'application/json' } });
        if (!res.ok) throw new Error(`Hugging Face answered HTTP ${res.status}`);
        const declared = Number(res.headers.get('content-length'));
        if (Number.isFinite(declared) && declared > MAX_ANSWER_BYTES) throw new Error('the answer from Hugging Face is too large');
        const text = await res.text();
        if (text.length > MAX_ANSWER_BYTES) throw new Error('the answer from Hugging Face is too large');
        return JSON.parse(text);
    };
}

async function search(words, { fetchJson }) {
    const q = typeof words === 'string' ? words.trim() : '';
    if (!q || q.length > 100) throw new Error('search words must be 1 to 100 characters');
    // The list leaves out "gated" unless it is asked for; a repository whose
    // gated value is missing is treated as gated, so the fields are named.
    const url = `https://${HOST}/api/models?search=${encodeURIComponent(q)}&filter=gguf&sort=downloads&limit=${SEARCH_LIMIT}${EXPAND}`;
    const list = await fetchJson(url);
    return (Array.isArray(list) ? list : [])
        .filter((m) => m && validRepoId(m.id) && isOpen(m))
        .map((m) => ({ id: m.id, downloads: Number(m.downloads) || 0, likes: Number(m.likes) || 0, licence: licenceOf(m) }));
}

async function files(repo, { fetchJson }) {
    if (!validRepoId(repo)) throw new Error('invalid repository name');
    const meta = await fetchJson(`https://${HOST}/api/models/${repo}`);
    if (!meta || meta.private === true) throw new Error('the repository is private');
    if (meta.gated !== false) throw new Error('the repository is gated: it needs a Hugging Face account');
    if (typeof meta.sha !== 'string' || !COMMIT_RE.test(meta.sha)) throw new Error('the repository has no commit to pin the download to');
    const tree = await fetchJson(`https://${HOST}/api/models/${repo}/tree/${meta.sha}`);
    const out = (Array.isArray(tree) ? tree : [])
        .filter((f) => f && f.type === 'file' && isOfferedFile(f.path) && f.lfs
            && typeof f.lfs.oid === 'string' && SHA256_RE.test(f.lfs.oid)
            && Number.isSafeInteger(f.lfs.size) && f.lfs.size > 0)
        .map((f) => ({
            filename: f.path,
            size_bytes: f.lfs.size,
            sha256: f.lfs.oid,
            quant: quantOf(f.path),
            url: `https://${HOST}/${repo}/resolve/${meta.sha}/${encodeURIComponent(f.path)}`,
        }))
        .sort((a, b) => a.size_bytes - b.size_bytes);
    return { repo, revision: meta.sha, licence: licenceOf(meta), files: out };
}

async function pick(repo, filename, { fetchJson }) {
    if (typeof filename !== 'string' || !filename) throw new Error('invalid file name');
    const listing = await files(repo, { fetchJson });
    const f = listing.files.find((x) => x.filename === filename);
    if (!f) throw new Error(`${filename} is not offered from ${repo}`);
    return { ...f, repo, licence: listing.licence };
}

module.exports = { search, files, pick, makeFetchJson, validRepoId, isOfferedFile, quantOf, MAX_ANSWER_BYTES };
