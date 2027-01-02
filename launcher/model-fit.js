// =============================================================================
// FILE: launcher/model-fit.js
// PURPOSE:
//   Whether a model suits this computer, in words a person can use: "Runs
//   well on this computer". The first-run welcome (first-run.js), the list of
//   models and the search on Hugging Face all say it from here.
//
//   It looks at what the computer has, not at what is free at this moment: a
//   game or a browser that happens to be open must not decide which model a
//   person downloads. Whether a model can start right now is another question,
//   which the NODE daemon answers when it starts one (vram-admission.js).
//
//   Memory. A model needs its weights and 1 GiB (vram-admission.estimate).
//     - Graphics card: its memory, summed over the cards the daemon uses, less
//       GPU_RESERVE_MIB for each (the screen and the engine). What doesn't fit
//       there goes to ordinary memory, as the engine does it (--fit). A lookup
//       table inside the file (table_bytes) is always in ordinary memory.
//     - Apple: 75% of the memory the graphics part shares with the system.
//     - No graphics card: ordinary memory.
//   Up to half of the ordinary memory leaves enough for other programs. The
//   daemon allows more: all but RAM_KEPT_MIB (hostsafety.RAMKeptBytes).
//
//   Speed. Each word of an answer reads the model's weights once (readBytes),
//   so the speed is the memory's speed divided by that. Ordinary memory is
//   much slower than a graphics card's: READ_LIMIT is the most a model may
//   read from it for each word and still answer about as fast as a person
//   reads. A mixture of experts reads only a small part of its weights.
//
//   Pure functions; the main process calls them with the daemon's GET /v1/gpus answer
//   and os.totalmem(), and the tests with fakes.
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
const RAM_KEPT_MIB = 4096;
// The most a model may read for each word; no limit on a graphics card.
const READ_LIMIT = Object.freeze({ cpu: 3 * GIB, unified: 8 * GIB });

const LEVELS = Object.freeze({
    well: 'Runs well on this computer',
    tight: 'Runs, but leaves little memory for other programs',
    slow: 'Runs, but slowly on this computer',
    large: 'Too large for this computer',
    unknown: "Not checked: this computer's graphics card could not be read",
});

const gb = vramAdmission.gb;

/** The weights a model reads for each word it writes, in bytes. */
function readBytes(entry) {
    return entry.read_bytes || entry.approx_size_bytes - (entry.table_bytes || 0);
}

/** Why the graphics cards could not be read, or null when they could. */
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
        const why = gpuResult.unused ? 'The graphics card in this computer can\'t be used now' : gpuResult.gpus.some(Boolean) ? 'The graphics card in this computer has no memory of its own' : 'No graphics card was found';
        return { kind: 'cpu', budgetMiB, freeMiB: Number.isFinite(free) && free > 0 ? Math.floor(free / MIB) : -1,
            has: `${why}, so it runs on the processor, in up to ${gb(budgetMiB)} GB of this computer's ${gb(ramMiB)} GB of memory.` };
    }
    const freeMiB = now.measured ? now.freeMiB : -1;
    if (now.kind === 'unified') {
        const budgetMiB = ramMiB > 0 ? Math.floor(ramMiB * UNIFIED_FRACTION) : now.totalMiB;
        return { kind: 'unified', budgetMiB, freeMiB,
            has: `This computer can use ${gb(budgetMiB)} GB of its memory for models.` };
    }
    const gpus = vramAdmission.offloadGpus(gpuResult.gpus).length;
    return { kind: 'vram', budgetMiB: Math.max(0, now.totalMiB - GPU_RESERVE_MIB * gpus), freeMiB,
        has: gpus > 1 ? `This computer's ${gpus} graphics cards have ${gb(now.totalMiB)} GB of memory.` : `This computer's graphics card has ${gb(now.totalMiB)} GB of memory.` };
}

/** What a model needs in the memory it runs from, in MiB: on a graphics card, without its table. */
function needMiB(entry, kind) {
    const apart = (kind === 'vram' && entry.table_bytes) || 0;
    return vramAdmission.estimate(entry.approx_size_bytes - apart).requiredMiB;
}

/**
 * How well a model suits this computer: { level, text, memory }.
 *   entry      { approx_size_bytes, read_bytes?, table_bytes? }
 *   computer   { gpuResult, gpuError, totalRamBytes }
 * level is one of LEVELS, text what to say about it, and memory a sentence
 * with the figures.
 */
function suit(entry, { gpuResult, gpuError, totalRamBytes = 0 } = {}) {
    const why = unreadable(gpuResult, gpuError);
    if (why || !(Number(entry && entry.approx_size_bytes) > 0)) return answer('unknown', why ? `The graphics card could not be read: ${why}.` : '');
    const { kind, budgetMiB, has } = capacity(gpuResult, totalRamBytes);
    const need = needMiB(entry, kind);
    const memory = `It needs about ${gb(need)} GB. ${has}`;
    if (kind === 'unified') {
        if (need > budgetMiB) return answer('large', memory);
        return answer(readBytes(entry) > READ_LIMIT.unified ? 'slow' : 'well', memory);
    }
    // What is in ordinary memory: everything, or what the card has no room
    // for and the table.
    const ramMiB = Math.floor(Number(totalRamBytes) / MIB) || 0;
    const card = kind === 'vram' ? budgetMiB : 0;
    const beside = Math.max(0, need - card);
    const inRam = beside + (kind === 'vram' ? Math.ceil((entry.table_bytes || 0) / MIB) : 0);
    if (inRam > Math.max(ramMiB * CPU_RAM_FRACTION, ramMiB - RAM_KEPT_MIB)) return answer('large', memory);
    const part = Math.min(1, beside / need);
    if (readBytes(entry) * part > READ_LIMIT.cpu) return answer('slow', memory);
    return answer(inRam > ramMiB * CPU_RAM_FRACTION ? 'tight' : 'well', memory);
}

const answer = (level, memory) => ({ level, text: LEVELS[level], memory });

/**
 * The part of its weights a model reads for each word, from its name. A
 * mixture of experts often says it: "35B-A3B" has 35 billion weights and
 * reads 3 billion, "8x7B" has 8 experts and asks 2. Every other model: all.
 */
function shareRead(name) {
    const active = /(\d+(?:\.\d+)?)B-A(\d+(?:\.\d+)?)B(?![a-z0-9])/i.exec(String(name));
    if (active && Number(active[2]) < Number(active[1])) return Number(active[2]) / Number(active[1]);
    const experts = /(?:^|[^0-9a-z])(\d+)x\d+(?:\.\d+)?B(?![a-z0-9])/i.exec(String(name));
    return experts && Number(experts[1]) > 2 ? 2 / Number(experts[1]) : 1;
}

/** A file of a repository as suit() takes it: { filename, size_bytes }. */
const asEntry = (f) => ({ approx_size_bytes: f.size_bytes, read_bytes: Math.round(f.size_bytes * shareRead(f.filename)) });

// From the smallest to the largest version of a model that is worth
// offering first: below 4 bits the answers get clearly weaker, and above 8
// bits nobody can tell the difference.
const FIRST_BITS = 4;
const LAST_BITS = 8;
const RANK = ['well', 'tight', 'slow'];

/** The bits of a version ("Q4_K_M" has 4), or 0 when its name doesn't say. */
function bitsOf(quant) {
    const m = /^(?:I?Q|B?F)(\d+)/i.exec(String(quant || ''));
    return m ? Number(m[1]) : 0;
}

/** What a version means, for a person who has never heard of "Q4_K_M". */
function versionText(quant) {
    const bits = bitsOf(quant);
    if (!bits) return '';
    if (/QAT/i.test(quant)) return `stored with ${bits} bits, for which its maker trained it: nearly as good as the full model`;
    if (bits < FIRST_BITS) return `stored with ${bits} bits: the smallest, with clearly weaker answers`;
    if (bits === FIRST_BITS) return 'stored with 4 bits: the usual choice, much smaller and nearly as good as the full model';
    if (bits < LAST_BITS) return `stored with ${bits} bits: a little better and larger than the usual 4`;
    if (bits === LAST_BITS) return 'stored with 8 bits: practically as good as the full model, and twice the size of 4';
    return 'the full model: very large, and not noticeably better than 8 bits';
}

/**
 * The file to offer first: the best quality that runs well here; else one
 * that leaves little memory, else a slow one, and then the smallest.
 * files: [{ filename, size_bytes, quant, suit }]. null when none can run.
 */
function best(files) {
    for (const level of RANK) {
        const at = files.filter((f) => f.suit && f.suit.level === level).sort((a, b) => a.size_bytes - b.size_bytes);
        const usual = at.filter((f) => bitsOf(f.quant) >= FIRST_BITS && bitsOf(f.quant) <= LAST_BITS);
        if (usual.length) return level === 'slow' ? usual[0] : usual[usual.length - 1];
        if (at.length) return level === 'slow' ? at[0] : at[at.length - 1];
    }
    return null;
}

module.exports = {
    LEVELS, READ_LIMIT, CPU_RAM_FRACTION, readBytes, unreadable, capacity, needMiB, suit, shareRead, asEntry, bitsOf, versionText, best, gb,
};
