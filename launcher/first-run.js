// =============================================================================
// FILE: launcher/first-run.js
// PURPOSE:
//   The first-run welcome's recommendation (#302, part of #296): the best
//   model from the catalogue for this computer, and a short description of
//   the hardware. Pure functions; main.js calls them with the daemon's
//   GET /v1/gpus answer and os.totalmem(), and the tests with fakes.
//
//   Candidates: catalogue entries with recommended: true and a pinned
//   sha256 (model-catalog.js), so a recommended download is always checked.
//   The catalogue lists them from the simplest to the best, and the
//   recommendation is the best one that fits and answers quickly enough.
//
//   Memory: what the computer has, not what is free at this moment. A game
//   or a browser open during the welcome must not decide which model the
//   person gets. Which memory counts follows the VRAM admission check (#28,
//   vram-admission.js memoryBudget):
//     - GPU memory: the total, summed over the GPUs the daemon offloads to,
//       less GPU_RESERVE_MIB for each (the screen and the engine; the
//       daemon's own check keeps the same reserve, --fit-target). A lookup
//       table in the file (table_bytes) stays in ordinary memory: it must
//       fit in half of that instead;
//     - Apple: 75% of the memory the GPU shares with the system;
//     - CPU only: half of system memory.
//   A model needs its weights + 1 GiB (vram-admission.estimate).
//
//   Speed: each word of an answer reads the model's weights once
//   (readBytes), so the speed is the memory's speed divided by that.
//   Ordinary memory is much slower than a graphics card's, so READ_LIMIT
//   caps what is recommended there.
//
//   Hardware that cannot be read: a small model (FALLBACK_ID), which runs
//   nearly everywhere, with the reason shown.
//
//   If nothing fits: the smallest candidate, with fits: false and a
//   warning. When too little memory is free right now for the recommended
//   model, "now" says so and what to do. The daemon checks again before it
//   loads the model.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const vramAdmission = require('./vram-admission');

const MIB = 1024 * 1024;
const GIB = 1024 * MIB;
const CPU_RAM_FRACTION = 0.5;
const UNIFIED_FRACTION = 0.75; // the share of memory macOS lets the GPU use
const GPU_RESERVE_MIB = 1024;
// The most a recommended model may read for each word; no limit on a graphics card.
const READ_LIMIT = Object.freeze({ cpu: 3 * GIB, unified: 8 * GIB });
const FALLBACK_ID = 'qwen3.5-2b-q4_k_m';

const gb = (mib) => (Math.max(0, mib) / 1024).toFixed(1);

/** The recommended models with a pinned digest, from the simplest to the best. */
function candidates(catalog) {
    return (Array.isArray(catalog) ? catalog : [])
        .filter((e) => e && e.recommended === true && typeof e.sha256 === 'string' && /^[0-9a-f]{64}$/.test(e.sha256));
}

/** The weights a model reads for each word it writes, in bytes. */
function readBytes(entry) {
    return entry.read_bytes || entry.approx_size_bytes - (entry.table_bytes || 0);
}

function unreadable(gpuResult, gpuError) {
    if (gpuError) return String(gpuError);
    if (!gpuResult || !Array.isArray(gpuResult.gpus)) return 'no answer from the NODE';
    const budget = vramAdmission.memoryBudget(gpuResult);
    if (budget.kind === 'unknown') return budget.note;
    return null;
}

/**
 * The memory a model may use on this computer:
 *   { kind, budgetMiB, freeMiB, has }
 * freeMiB is what is free right now, or -1 when that is not known. has is a
 * sentence that says which memory it is.
 */
function capacity(gpuResult, totalRamBytes, freeRamBytes) {
    const now = vramAdmission.memoryBudget(gpuResult, { totalRamBytes });
    const ramMiB = Math.floor(Number(totalRamBytes) / MIB) || 0;
    if (now.kind === 'cpu') {
        const budgetMiB = Math.floor(ramMiB * CPU_RAM_FRACTION);
        const free = Number(freeRamBytes);
        return { kind: 'cpu', budgetMiB, freeMiB: Number.isFinite(free) && free > 0 ? Math.floor(free / MIB) : -1,
            has: `No GPU was found, so it runs on the CPU, in up to ${gb(budgetMiB)} GB of this computer's ${gb(ramMiB)} GB of memory.` };
    }
    const freeMiB = now.measured ? now.freeMiB : -1;
    if (now.kind === 'unified') {
        const budgetMiB = ramMiB > 0 ? Math.floor(ramMiB * UNIFIED_FRACTION) : now.totalMiB;
        return { kind: 'unified', budgetMiB, freeMiB,
            has: `This computer has ${gb(budgetMiB)} GB of memory for the GPU (shared with the system).` };
    }
    const gpus = vramAdmission.offloadGpus(gpuResult.gpus).length;
    return { kind: 'vram', budgetMiB: Math.max(0, now.totalMiB - GPU_RESERVE_MIB * gpus), freeMiB,
        has: `This computer has ${gb(now.totalMiB)} GB of GPU memory.` };
}

/**
 * recommend({ catalog, gpuResult, gpuError, totalRamBytes, freeRamBytes })
 *   -> { entry, fits, reason, now, budgetMiB, kind }
 * entry is null only when the catalogue has no candidate. now is '' or a
 * remark about the memory that is free at this moment.
 */
function recommend({ catalog, gpuResult, gpuError, totalRamBytes = 0, freeRamBytes } = {}) {
    const list = candidates(catalog);
    if (list.length === 0) {
        return { entry: null, fits: false, reason: 'The catalogue has no recommended model.', now: '', budgetMiB: -1, kind: 'none' };
    }
    const why = unreadable(gpuResult, gpuError);
    if (why) {
        const entry = list.find((e) => e.id === FALLBACK_ID) || list[0];
        return { entry, fits: true, now: '', budgetMiB: -1, kind: 'unknown',
            reason: `We could not read this computer's GPU (${why}), so we suggest a small model that runs on almost any computer.` };
    }
    const { kind, budgetMiB, freeMiB, has } = capacity(gpuResult, totalRamBytes, freeRamBytes);
    // On a graphics card, a lookup table stays in ordinary memory.
    const apart = (e) => (kind === 'vram' && e.table_bytes) || 0;
    const needMiB = (e) => vramAdmission.estimate(e.approx_size_bytes - apart(e)).requiredMiB;
    const fitting = list.filter((e) => needMiB(e) <= budgetMiB
        && readBytes(e) <= (READ_LIMIT[kind] || Infinity)
        && apart(e) <= totalRamBytes * CPU_RAM_FRACTION);
    if (fitting.length === 0) {
        return { entry: list[0], fits: false, now: '', budgetMiB, kind,
            reason: `Even the smallest model may not fit: it needs about ${gb(needMiB(list[0]))} GB. ${has} It is offered anyway; close other programs first.` };
    }
    const entry = fitting[fitting.length - 1];
    const need = needMiB(entry);
    const now = freeMiB >= 0 && freeMiB < need
        ? `Only ${gb(freeMiB)} GB is free right now. Close other programs that use much ${kind === 'vram' ? 'GPU memory, such as games,' : 'memory'} before you start the model.`
        : '';
    return { entry, fits: true, now, budgetMiB, kind,
        reason: `The best of our recommended models for this computer: it needs about ${gb(need)} GB. ${has}` };
}

/** { gpu, ram }: one line each, for the welcome's "This computer" step. */
function hardwareSummary({ gpuResult, gpuError, totalRamBytes = 0 } = {}) {
    const ram = `${gb(Math.floor(Number(totalRamBytes) / MIB) || 0)} GB`;
    const why = unreadable(gpuResult, gpuError);
    if (why) return { gpu: `The GPU could not be read (${why}).`, ram };
    const gpus = gpuResult.gpus.filter(Boolean);
    if (gpus.length === 0) return { gpu: 'No GPU found: models run on the CPU.', ram };
    const gpu = gpus.map((g) => {
        const total = Number(g.vram_total_mib) > 0 ? `, ${gb(Number(g.vram_total_mib))} GB` : (g.unified_memory || g.vendor === 'apple' ? ', shared memory' : '');
        return `${String(g.name || g.vendor || 'GPU')}${total}`;
    }).join('; ');
    return { gpu, ram };
}

module.exports = { recommend, hardwareSummary, candidates, readBytes, READ_LIMIT, FALLBACK_ID };
