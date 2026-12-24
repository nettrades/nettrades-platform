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
//
//   Budget, by the same rules as the VRAM admission check (#28,
//   vram-admission.js memoryBudget):
//     - GPU memory (free VRAM summed over the GPUs the daemon offloads to,
//       or 75% of unified memory on Apple when the free figure is unknown);
//     - CPU only: half of system memory, and no model larger than
//       CPU_MAX_BYTES (the 4B model), so answers on a CPU stay usable;
//     - hardware that cannot be read: the 1.7B model (FALLBACK_ID), which
//       runs on almost any computer, and the reason says so.
//   The recommendation is the largest candidate whose estimate (weights +
//   1 GiB, vram-admission.estimate) fits the budget. If none fits, the
//   smallest candidate, with fits: false and a warning.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const vramAdmission = require('./vram-admission');

const MIB = 1024 * 1024;
const GIB = 1024 * MIB;
const CPU_RAM_FRACTION = 0.5;
const CPU_MAX_BYTES = 3 * GIB; // the 4B model (~2.3 GiB); the 8B is too slow on a CPU
const FALLBACK_ID = 'qwen3-1.7b-q4_k_m';

const gb = (mib) => (Math.max(0, mib) / 1024).toFixed(1);

function candidates(catalog) {
    return (Array.isArray(catalog) ? catalog : [])
        .filter((e) => e && e.recommended === true && typeof e.sha256 === 'string' && /^[0-9a-f]{64}$/.test(e.sha256))
        .sort((a, b) => a.approx_size_bytes - b.approx_size_bytes);
}

function unreadable(gpuResult, gpuError) {
    if (gpuError) return String(gpuError);
    if (!gpuResult || !Array.isArray(gpuResult.gpus)) return 'no answer from the NODE';
    const budget = vramAdmission.memoryBudget(gpuResult);
    if (budget.kind === 'unknown') return budget.note;
    return null;
}

/**
 * recommend({ catalog, gpuResult, gpuError, totalRamBytes })
 *   -> { entry, fits, reason, budgetMiB, kind }
 * entry is null only when the catalogue has no candidate.
 */
function recommend({ catalog, gpuResult, gpuError, totalRamBytes = 0 } = {}) {
    const list = candidates(catalog);
    if (list.length === 0) {
        return { entry: null, fits: false, reason: 'The catalogue has no recommended model.', budgetMiB: -1, kind: 'none' };
    }
    const why = unreadable(gpuResult, gpuError);
    if (why) {
        const entry = list.find((e) => e.id === FALLBACK_ID) || list[0];
        return { entry, fits: true, budgetMiB: -1, kind: 'unknown',
            reason: `We could not read this computer's GPU (${why}), so we suggest a small model that runs on almost any computer.` };
    }
    const budget = vramAdmission.memoryBudget(gpuResult, { totalRamBytes });
    let budgetMiB = budget.freeMiB;
    let pool = list;
    let where;
    if (budget.kind === 'cpu') {
        budgetMiB = Math.floor(budget.totalMiB * CPU_RAM_FRACTION);
        pool = list.filter((e) => e.approx_size_bytes <= CPU_MAX_BYTES);
        where = `no GPU was found, so it runs on the CPU in system memory (${gb(budgetMiB)} GB of ${gb(budget.totalMiB)} GB used as the limit)`;
    } else if (budget.kind === 'unified') {
        where = `${gb(budgetMiB)} GB of GPU memory (shared with the system)`;
    } else {
        where = `${gb(budgetMiB)} GB of free GPU memory`;
    }
    const fitting = pool.filter((e) => {
        const est = vramAdmission.estimate(e.approx_size_bytes);
        return est && est.requiredMiB <= budgetMiB;
    });
    if (fitting.length === 0) {
        return { entry: list[0], fits: false, budgetMiB, kind: budget.kind,
            reason: `Even the smallest model may not fit: ${where}. It is offered anyway; close other programs first.` };
    }
    const entry = fitting[fitting.length - 1];
    const need = vramAdmission.estimate(entry.approx_size_bytes).requiredMiB;
    return { entry, fits: true, budgetMiB, kind: budget.kind,
        reason: `The largest recommended model that fits: it needs about ${gb(need)} GB and this computer has ${where}.` };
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

module.exports = { recommend, hardwareSummary, candidates, CPU_MAX_BYTES, FALLBACK_ID };
