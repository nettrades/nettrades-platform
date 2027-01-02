// =============================================================================
// FILE: launcher/first-run.js
// PURPOSE:
//   The first-run welcome's recommendation (#302, part of #296): the best
//   model from the catalogue for this computer, and a short description of
//   the hardware. Pure functions; the main process calls them with the daemon's
//   GET /v1/gpus answer and os.totalmem(), and the tests with fakes.
//
//   Candidates: catalogue entries with recommended: true and a pinned
//   sha256 (model-catalog.js), so a recommended download is always checked.
//   The catalogue lists them from the simplest to the best, and the
//   recommendation is the best one that fits and answers quickly enough.
//
//   Which memory counts and how fast a model answers: model-fit.js, which
//   says the same for every model in the list. The recommendation is
//   stricter than "runs well": on a graphics card the whole model must fit
//   (a lookup table in half of the ordinary memory), on a Mac in the memory
//   shared with the GPU, and without a graphics card in half of the memory.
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

const { READ_LIMIT, CPU_RAM_FRACTION, readBytes, unreadable, capacity, needMiB: needOf, gb } = require('./model-fit');

const MIB = 1024 * 1024;
const FALLBACK_ID = 'qwen3.5-2b-q4_k_m';

// What stays free on the drive after a download: a full drive stops more
// than the Launcher.
const DISK_KEPT = 1024 * MIB;

/** Whether a download has room. A size or a drive that isn't known doesn't stop it. */
const hasRoom = (sizeBytes, freeBytes) => !(freeBytes >= 0) || !(sizeBytes > 0) || sizeBytes + DISK_KEPT <= freeBytes;

/** The recommended models with a pinned digest, from the simplest to the best. */
function candidates(catalog) {
    return (Array.isArray(catalog) ? catalog : [])
        .filter((e) => e && e.recommended === true && typeof e.sha256 === 'string' && /^[0-9a-f]{64}$/.test(e.sha256));
}

/**
 * recommend({ catalog, gpuResult, gpuError, totalRamBytes, freeRamBytes, freeDiskBytes })
 *   -> { entry, fits, reason, now, budgetMiB, kind }
 * entry is null only when the catalogue has no candidate. now is '' or a
 * remark about the memory that is free at this moment. freeDiskBytes is the
 * room on the drive for models; without it, or below zero, it is not known
 * and doesn't count.
 */
function recommend({ catalog, gpuResult, gpuError, totalRamBytes = 0, freeRamBytes, freeDiskBytes = -1 } = {}) {
    const list = candidates(catalog);
    if (list.length === 0) {
        return { entry: null, fits: false, reason: 'The catalogue has no recommended model.', now: '', budgetMiB: -1, kind: 'none' };
    }
    const why = unreadable(gpuResult, gpuError);
    if (why) {
        const entry = list.find((e) => e.id === FALLBACK_ID) || list[0];
        return { entry, fits: true, now: '', budgetMiB: -1, kind: 'unknown',
            reason: `We could not read this computer's graphics card (${why}), so we suggest a small model that runs on almost any computer.` };
    }
    const { kind, budgetMiB, freeMiB, has } = capacity(gpuResult, totalRamBytes, freeRamBytes);
    // On a graphics card, a lookup table stays in ordinary memory.
    const apart = (e) => (kind === 'vram' && e.table_bytes) || 0;
    const needMiB = (e) => needOf(e, kind);
    const fitting = list.filter((e) => needMiB(e) <= budgetMiB
        && readBytes(e) <= (READ_LIMIT[kind] || Infinity)
        && apart(e) <= totalRamBytes * CPU_RAM_FRACTION);
    if (fitting.length === 0) {
        return { entry: list[0], fits: false, now: '', budgetMiB, kind,
            reason: `Even the smallest model may not fit: it needs about ${gb(needMiB(list[0]))} GB. ${has} It is offered anyway; close other programs first.` };
    }
    const best = fitting[fitting.length - 1];
    const withRoom = fitting.filter((e) => hasRoom(e.approx_size_bytes, freeDiskBytes));
    const free = `The drive for models has ${gb(Math.floor(freeDiskBytes / MIB))} GB free.`;
    if (withRoom.length === 0) {
        return { entry: fitting[0], fits: false, now: '', budgetMiB, kind,
            reason: `There is too little room for a model. ${free} The smallest one for this computer needs ${gb(Math.ceil(fitting[0].approx_size_bytes / MIB))} GB: make room first.` };
    }
    const entry = withRoom[withRoom.length - 1];
    const need = needMiB(entry);
    const now = freeMiB >= 0 && freeMiB < need
        ? `Only ${gb(freeMiB)} GB is free right now. Close other programs that use much ${kind === 'vram' ? 'graphics memory, such as games,' : 'memory'} before you start the model.`
        : '';
    return { entry, fits: true, now, budgetMiB, kind,
        reason: entry === best
            ? `The best of our recommended models for this computer: it needs about ${gb(need)} GB. ${has}`
            : `The best one that there is room for. ${free} This computer could also run ${best.name}, a download of ${gb(Math.ceil(best.approx_size_bytes / MIB))} GB.` };
}

/** { gpu, ram }: one line each, for the welcome's "This computer" step. */
function hardwareSummary({ gpuResult, gpuError, totalRamBytes = 0 } = {}) {
    const ram = `${gb(Math.floor(Number(totalRamBytes) / MIB) || 0)} GB`;
    const why = unreadable(gpuResult, gpuError);
    if (why) return { gpu: `could not be read (${why})`, ram };
    const gpus = gpuResult.gpus.filter(Boolean);
    if (gpus.length === 0) return { gpu: gpuResult.unused ? 'it can\'t be used now, so models run on the processor' : 'none found, so models run on the processor', ram };
    const gpu = gpus.map((g) => {
        const total = Number(g.vram_total_mib) > 0 ? `, ${gb(Number(g.vram_total_mib))} GB` : (g.unified_memory || g.vendor === 'apple' ? ', shared memory' : '');
        return `${String(g.name || g.vendor || 'not named')}${total}`;
    }).join('; ');
    return { gpu, ram };
}

module.exports = { recommend, hasRoom, hardwareSummary, candidates, readBytes, READ_LIMIT, FALLBACK_ID };
