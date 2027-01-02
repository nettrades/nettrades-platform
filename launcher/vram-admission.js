// =============================================================================
// FILE: launcher/vram-admission.js
// PURPOSE:
//   VRAM admission controller (issue #28, STRATEGIC-ROADMAP.md §4 Phase 2).
//   Before the Launcher asks the Node daemon to load a model, decide whether
//   it fits in GPU memory, so a first run never ends in an out-of-memory
//   crash or a model that spills to swap.
//
//   Inputs, all from the daemon's existing API (no daemon change):
//     GET /v1/models  size_bytes of each downloaded .gguf
//     GET /v1/gpus    gpu.Result {gpus: [gpu.Info], errors}
//     GET /health     "model": the model llama-server has loaded now
//
//   Requirement (estimate, documented in the PR):
//     weights  = the .gguf file size (weights are loaded as stored)
//     required = weights + 1 GiB headroom (KV cache + compute buffers at the
//                default context)
//     minimum  = weights + 256 MiB (the smallest useful context)
//
//   Which memory counts mirrors the daemon's offload rule
//   (gpu.Result.HasOffloadGPU, daemon.go llamaArgsFor):
//     - any Apple GPU or discrete GPU (not unified, VRAM total > 0): the
//       daemon runs llama-server with -ngl 99 (every layer on the GPU), and
//       llama.cpp splits layers across all GPUs, so free VRAM is summed;
//     - Apple / unified memory with no free figure: 75% of total RAM (the
//       share macOS lets the GPU wire by default) is the budget;
//     - otherwise the daemon runs on the CPU (-ngl 0): system RAM.
//
//   Badges and decisions:
//     green  required <= free                    start
//     amber  minimum <= free < required          start, warn: reduced context
//     red    free < minimum                      REFUSE (exact message below),
//                                                unless the user enabled the
//                                                advanced override
//     unknown: telemetry failed or the size is unknown -> start, log why
//
//   Never block on uncertainty: a free figure of -1 (vendor tool cannot say),
//   the unified-memory heuristic, CPU mode, or a failed / timed-out
//   /v1/gpus call only ever WARN. A telemetry failure must never stop a user
//   from loading a model (fail-open). Only a measured shortfall refuses.
//
//   Pure functions plus one async evaluate() over an injected client, so it
//   is unit-tested with node:test and fake gpu.Result payloads.
//
//   The daemon's check comes first (#102). The NODE daemon checks memory
//   itself before every load (GET /v1/models/fit; a refused load answers
//   409), from free GPU memory above the --fit-target reserve, free system
//   memory up to the engine's allowance, and the model's KV cache read from
//   its file. For a downloaded model the Launcher shows that answer
//   (fromDaemon, source 'daemon'). The estimate below is used only for a
//   catalogue model not downloaded yet, and when the daemon can't answer
//   (an older daemon without the route, or an error): source 'estimate'.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const MIB = 1024 * 1024;
const HEADROOM_MIB = 1024;          // KV cache + compute buffers, default context
const MIN_CONTEXT_MIB = 256;        // smallest useful context
const UNIFIED_BUDGET_FRACTION = 0.75;

/** "12.3" GB (GiB, one decimal) for messages. */
function gb(mib) {
    return (Math.max(0, mib) / 1024).toFixed(1);
}

/**
 * Memory estimate for a model file. Returns null when the size is unusable.
 *   { weightsMiB, requiredMiB, minimumMiB }
 */
function estimate(sizeBytes) {
    const n = Number(sizeBytes);
    if (!Number.isFinite(n) || n <= 0) return null;
    const weightsMiB = Math.ceil(n / MIB);
    return { weightsMiB, requiredMiB: weightsMiB + HEADROOM_MIB, minimumMiB: weightsMiB + MIN_CONTEXT_MIB };
}

/** The GPUs the daemon offloads to (mirror of gpu.Result.HasOffloadGPU). */
function offloadGpus(gpus) {
    return (Array.isArray(gpus) ? gpus : []).filter((g) => g && (g.vendor === 'apple'
        || (!g.unified_memory && Number(g.vram_total_mib) > 0)));
}

/**
 * The memory budget a model is loaded into.
 *   { kind: 'vram' | 'unified' | 'cpu' | 'unknown', freeMiB, totalMiB, measured, note }
 * `measured` is true only when every offload GPU reported a free figure:
 * only a measured budget can refuse a model.
 */
function memoryBudget(gpuResult, { totalRamBytes = 0 } = {}) {
    const ramMiB = Math.floor(Number(totalRamBytes) / MIB) || 0;
    const all = gpuResult && Array.isArray(gpuResult.gpus) ? gpuResult.gpus : [];
    const errors = gpuResult && gpuResult.errors && typeof gpuResult.errors === 'object' ? gpuResult.errors : {};
    const off = offloadGpus(all);
    if (off.length === 0) {
        if (all.length === 0 && Object.keys(errors).length > 0) {
            // No GPU listed, but a vendor tool failed: we cannot tell CPU from a
            // GPU we failed to read. Do not guess.
            return { kind: 'unknown', freeMiB: -1, totalMiB: -1, measured: false,
                note: 'GPU detection reported errors: ' + Object.entries(errors).map(([k, v]) => `${k}: ${v}`).join('; ') };
        }
        return { kind: 'cpu', freeMiB: ramMiB, totalMiB: ramMiB, measured: false, note: 'no GPU offload: runs on the CPU from system RAM' };
    }
    const totalMiB = off.reduce((s, g) => s + Math.max(0, Number(g.vram_total_mib) || 0), 0);
    const allFree = off.every((g) => Number.isFinite(Number(g.vram_free_mib)) && Number(g.vram_free_mib) >= 0);
    if (allFree) {
        const freeMiB = off.reduce((s, g) => s + Number(g.vram_free_mib), 0);
        const unified = off.some((g) => g.vendor === 'apple' || g.unified_memory);
        return { kind: unified ? 'unified' : 'vram', freeMiB, totalMiB: totalMiB || freeMiB, measured: true, note: '' };
    }
    if (off.some((g) => g.vendor === 'apple' || g.unified_memory)) {
        const budget = Math.floor(ramMiB * UNIFIED_BUDGET_FRACTION);
        return { kind: 'unified', freeMiB: budget, totalMiB: ramMiB, measured: false,
            note: `free GPU memory unknown; estimated as ${Math.round(UNIFIED_BUDGET_FRACTION * 100)}% of ${gb(ramMiB)} GB unified RAM` };
    }
    return { kind: 'vram', freeMiB: totalMiB, totalMiB, measured: false,
        note: 'free VRAM unknown (vendor tool did not report it); compared with total VRAM' };
}

function refusalMessage(requiredMiB, freeMiB) {
    return `This model needs ~${gb(requiredMiB)} GB; only ${gb(freeMiB)} GB free. Close other GPU apps or choose a smaller model.`;
}

/**
 * Decide one model.
 *   model          model id (file name) to load
 *   sizeBytes      its size from /v1/models (undefined = unknown)
 *   gpuResult      the /v1/gpus body, or null with gpuError set
 *   gpuError       why /v1/gpus failed (string), if it did
 *   loaded         model llama-server has loaded now ('' = none)
 *   loadedSizeBytes size of the loaded model (its memory is freed on a swap)
 *   override       the user enabled "allow models that may not fit"
 *   totalRamBytes  os.totalmem()
 * Returns { decision: 'allow'|'warn'|'refuse', badge: 'green'|'amber'|'red'|'unknown',
 *           message, requiredMiB, minimumMiB, freeMiB, budget }
 */
function admit({ model, sizeBytes, gpuResult, gpuError, loaded = '', loadedSizeBytes, override = false, totalRamBytes = 0 } = {}) {
    const est = estimate(sizeBytes);
    const base = { requiredMiB: est ? est.requiredMiB : -1, minimumMiB: est ? est.minimumMiB : -1, freeMiB: -1, budget: null };
    if (gpuError) {
        return { ...base, decision: 'allow', badge: 'unknown',
            message: `Could not read GPU memory (${gpuError}); loading without a memory check.` };
    }
    if (!est) {
        return { ...base, decision: 'allow', badge: 'unknown', message: 'Model size unknown; loading without a memory check.' };
    }
    const budget = memoryBudget(gpuResult, { totalRamBytes });
    let free = budget.freeMiB;
    if (budget.kind === 'unknown') {
        return { ...base, budget, decision: 'allow', badge: 'unknown',
            message: `${budget.note}; loading without a memory check.` };
    }
    // The daemon stops the loaded model before it starts another, so the
    // loaded model's memory counts as free (never above the total).
    const loadedEst = loaded && loaded !== model ? estimate(loadedSizeBytes) : null;
    if (loadedEst && budget.measured) free = Math.min(budget.totalMiB, free + loadedEst.requiredMiB);
    // The model that is already loaded is already using its memory.
    if (loaded && loaded === model) free = Math.min(budget.totalMiB, free + est.requiredMiB);

    const out = { ...base, freeMiB: free, budget };
    let badge;
    if (est.requiredMiB <= free) badge = 'green';
    else if (est.minimumMiB <= free) badge = 'amber';
    else badge = 'red';
    out.badge = badge;

    const where = budget.kind === 'cpu' ? 'system RAM' : budget.kind === 'unified' ? 'unified memory' : 'GPU memory';
    // CPU mode compares with TOTAL system RAM (see memoryBudget), so do not call it "free".
    const avail = budget.kind === 'cpu' ? `${gb(free)} GB system RAM (total)` : `${gb(free)} GB free ${where}`;
    if (loaded && loaded === model) {
        return { ...out, decision: 'allow', message: 'Already loaded.' };
    }
    if (badge === 'green') {
        return { ...out, decision: 'allow', message: `Fits: needs ~${gb(est.requiredMiB)} GB of ${avail}.` };
    }
    if (badge === 'amber') {
        return { ...out, decision: 'warn',
            message: `Fits only with a reduced context: needs ~${gb(est.requiredMiB)} GB at the default context; ${avail}.` + (budget.note ? ` (${budget.note})` : '') };
    }
    // red
    if (!budget.measured || budget.kind === 'cpu') {
        // Never refuse on an estimate or outside VRAM: warn.
        return { ...out, decision: 'warn',
            message: `May not fit: needs ~${gb(est.requiredMiB)} GB; about ${gb(free)} GB available in ${where}. Loading anyway because the free amount is not measured.` + (budget.note ? ` (${budget.note})` : '') };
    }
    if (override) {
        return { ...out, decision: 'warn',
            message: `${refusalMessage(est.requiredMiB, free)} Starting anyway: "Allow models that may not fit" is on.` };
    }
    return { ...out, decision: 'refuse', message: refusalMessage(est.requiredMiB, free) };
}

/**
 * The daemon's memory-check result (internal/admission Result) in the
 * Launcher's shape: { decision, badge, message, requiredMiB, freeMiB,
 * budget, source: 'daemon', daemon }.
 */
function fromDaemon(res) {
    const r = res || {};
    const toMiB = (b) => (typeof b === 'number' && b > 0 ? Math.ceil(b / MIB) : -1);
    const requiredMiB = toMiB(r.needed_bytes);
    const freeMiB = toMiB(r.available_bytes);
    const base = { requiredMiB, minimumMiB: requiredMiB, freeMiB, budget: null, source: 'daemon', daemon: r };
    const reason = typeof r.reason === 'string' ? r.reason : '';
    switch (r.verdict) {
    case 'fits':
        return { ...base, decision: 'allow', badge: 'green',
            message: `Fits: needs ~${gb(requiredMiB)} GB; ${gb(freeMiB)} GB available.` };
    case 'shorter_context':
        return { ...base, decision: 'warn', badge: 'amber',
            message: `Fits only with a shorter context: ${reason}.` };
    case 'refused':
        return { ...base, decision: 'refuse', badge: 'red', message: reason ? reason.charAt(0).toUpperCase() + reason.slice(1) + '.' : 'Does not fit in memory.' };
    default:
        if (r.setting === 'off') {
            return { ...base, decision: 'allow', badge: 'unknown',
                message: 'Not memory-checked: "Allow models that may not fit" is on.' };
        }
        return { ...base, decision: 'allow', badge: 'unknown',
            message: `Not memory-checked: ${reason || 'the figures could not be read'}; loading anyway.` };
    }
}

/**
 * Ask the daemon's check for a downloaded model. null when it can't answer
 * (no fit route on an older daemon, an error, or a non-200 answer): the
 * caller then uses the estimate.
 */
async function askDaemon(client, model) {
    if (!client || typeof client.fit !== 'function') return null;
    try {
        const r = await client.fit(model);
        if (r && r.status === 200 && r.json && typeof r.json.verdict === 'string') return fromDaemon(r.json);
    } catch (_) { /* fall back to the estimate */ }
    return null;
}

/** Run a promise-returning call; resolve { ok, value } or { ok: false, error }. */
async function settle(p) {
    try { return { ok: true, value: await p }; } catch (e) { return { ok: false, error: e && e.message ? e.message : String(e) }; }
}

/**
 * Gather the daemon's telemetry through `client` (a NodeClient: health(),
 * gpus(), models() resolving { status, json }) and decide `model`.
 * Never throws: every failure becomes "allow" (fail-open), and `log` is told.
 */
async function evaluate(client, model, { override = false, totalRamBytes = 0, log = () => { } } = {}) {
    const d = await askDaemon(client, model);
    if (d) {
        if (d.decision !== 'allow') log(`memory check (daemon): ${model}: ${d.decision} (${d.badge}): ${d.message}`);
        return d;
    }
    const [h, g, m] = await Promise.all([settle(client.health()), settle(client.gpus()), settle(client.models())]);
    return decideFrom({ model, h, g, m, override, totalRamBytes, log });
}

/** Every downloaded model with its badge (for the Models tab). */
async function evaluateAll(client, { override = false, totalRamBytes = 0, log = () => { } } = {}) {
    const [h, g, m] = await Promise.all([settle(client.health()), settle(client.gpus()), settle(client.models())]);
    const list = m.ok && m.value && m.value.status === 200 && m.value.json && Array.isArray(m.value.json.data) ? m.value.json.data : null;
    if (!list) {
        return { ok: false, error: m.ok ? `GET /v1/models answered ${m.value && m.value.status}` : m.error, models: [] };
    }
    const daemon = await Promise.all(list.map((x) => askDaemon(client, x.id)));
    const models = list.map((x, i) => ({ id: x.id, size_bytes: x.size_bytes, thinking: x.thinking, tools: x.tool_calling === true, vision: x.vision === true, allowed: x.allowed,
        ...(daemon[i] || decideFrom({ model: x.id, h, g, m, override, totalRamBytes, log: () => { } })) }));
    const first = models.find((x) => x.budget) || null;
    const gpuError = gpuErrorOf(g);
    if (gpuError) log(`VRAM admission: ${gpuError}; models are not memory-checked`);
    return { ok: true, models, budget: first ? first.budget : null, gpuError: gpuError || undefined,
        loaded: healthModel(h) };
}

// The model llama-server is actually serving. /health keeps reporting the
// last requested model even when its load failed and llama-server is
// crash-looping (engine.state "backoff"/"failed"), so a model only counts as
// loaded while the engine is "running". Otherwise a failed oversized model
// would be waved through as "Already loaded" and credited as free memory.
/**
 * Badges for catalogue entries ({ id, filename, approx_size_bytes }) before
 * or after download, from one round of /health, /v1/gpus, /v1/models.
 * A downloaded entry uses its real size; others use approx_size_bytes.
 * Never throws; telemetry failures give badge "unknown" (fail-open).
 */
async function evaluateCatalog(client, entries, { override = false, totalRamBytes = 0, log = () => { } } = {}) {
    const [h, g, m] = await Promise.all([settle(client.health()), settle(client.gpus()), settle(client.models())]);
    const list = m.ok && m.value && m.value.status === 200 && m.value.json && Array.isArray(m.value.json.data) ? m.value.json.data : [];
    const gpuError = gpuErrorOf(g);
    if (gpuError) log(`VRAM admission: ${gpuError}; catalogue badges not checked`);
    const loaded = healthModel(h);
    const sizeOf = (id) => { const e = list.find((x) => x && x.id === id); return e ? e.size_bytes : undefined; };
    const daemon = await Promise.all((entries || []).map((e) => (sizeOf(e.filename) !== undefined ? askDaemon(client, e.filename) : null)));
    return (entries || []).map((e, i) => {
        const real = sizeOf(e.filename);
        if (daemon[i]) {
            return { id: e.id, downloaded: true, size_bytes: real, approximate: false, ...daemon[i] };
        }
        const r = admit({ model: e.filename, sizeBytes: real !== undefined ? real : e.approx_size_bytes,
            gpuResult: gpuError ? null : g.value.json, gpuError, loaded,
            loadedSizeBytes: loaded ? sizeOf(loaded) : undefined, override, totalRamBytes });
        return { id: e.id, downloaded: real !== undefined, size_bytes: real !== undefined ? real : e.approx_size_bytes,
            approximate: real === undefined, ...r, source: 'estimate' };
    });
}

function healthModel(h) {
    const j = h.ok && h.value && h.value.status === 200 ? h.value.json : null;
    if (!j || typeof j.model !== 'string' || !j.engine || j.engine.state !== 'running') return '';
    return j.model;
}

function gpuErrorOf(g) {
    if (!g.ok) return `GET /v1/gpus failed: ${g.error}`;
    if (!g.value || g.value.status !== 200 || !g.value.json) return `GET /v1/gpus answered ${g.value && g.value.status}`;
    return '';
}

function decideFrom({ model, h, g, m, override, totalRamBytes, log }) {
    const list = m.ok && m.value && m.value.status === 200 && m.value.json && Array.isArray(m.value.json.data) ? m.value.json.data : [];
    const sizeOf = (id) => { const e = list.find((x) => x && x.id === id); return e ? e.size_bytes : undefined; };
    if (!m.ok || !m.value || m.value.status !== 200) {
        log(`VRAM admission: GET /v1/models ${m.ok ? 'answered ' + (m.value && m.value.status) : 'failed: ' + m.error}; size of ${model} unknown`);
    }
    const loaded = healthModel(h);
    const gpuError = gpuErrorOf(g);
    if (gpuError) log(`VRAM admission: ${gpuError}; allowing ${model} (fail-open)`);
    const r = admit({ model, sizeBytes: sizeOf(model), gpuResult: gpuError ? null : g.value.json, gpuError,
        loaded, loadedSizeBytes: loaded ? sizeOf(loaded) : undefined, override, totalRamBytes });
    if (r.decision !== 'allow') log(`VRAM admission: ${model}: ${r.decision} (${r.badge}): ${r.message}`);
    return { ...r, source: 'estimate' };
}

module.exports = {
    MIB, HEADROOM_MIB, MIN_CONTEXT_MIB, UNIFIED_BUDGET_FRACTION,
    estimate, offloadGpus, memoryBudget, admit, refusalMessage, evaluate, evaluateAll, evaluateCatalog, gb,
    fromDaemon,
};
