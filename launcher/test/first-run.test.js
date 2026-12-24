'use strict';
// First-run welcome: which model to recommend (#302, part of #296).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const cat = require('../model-catalog');
const { recommend, hardwareSummary, CPU_MAX_BYTES } = require('../first-run');

const GiB = 1024 ** 3;
const MiB = 1024 ** 2;
const nvidia = (totalGiB, freeGiB) => ({ gpus: [{ vendor: 'nvidia', name: 'RTX', unified_memory: false,
    vram_total_mib: totalGiB * 1024, vram_free_mib: freeGiB * 1024 }], errors: {} });
const pick = (args) => recommend({ catalog: cat.CATALOG, ...args });

test('a 24 GB GPU with 23 GB free gets the 32B model (~19.4 GB with headroom)', () => {
    // 32B: 19762150048 bytes = 18847 MiB weights + 1024 = ~19.4 GiB; fits 23 GB.
    const r = pick({ gpuResult: nvidia(24, 23), totalRamBytes: 64 * GiB });
    assert.strictEqual(r.entry.id, 'qwen3-32b-q4_k_m');
    assert.strictEqual(r.fits, true);
});

test('an 8 GB GPU with 7 GB free gets the 8B model', () => {
    const r = pick({ gpuResult: nvidia(8, 7), totalRamBytes: 32 * GiB });
    assert.strictEqual(r.entry.id, 'qwen3-8b-q4_k_m');
    assert.match(r.reason, /GPU memory/);
});

test('a 4 GB GPU gets the 1.7B model', () => {
    const r = pick({ gpuResult: nvidia(4, 3), totalRamBytes: 16 * GiB });
    assert.strictEqual(r.entry.id, 'qwen3-1.7b-q4_k_m');
});

test('Apple unified memory with no free figure uses 75% of RAM', () => {
    const apple = { gpus: [{ vendor: 'apple', name: 'M3', unified_memory: true, vram_total_mib: 0, vram_free_mib: -1 }], errors: {} };
    // 16 GiB * 0.75 = 12 GiB: the 14B (~9.4 GiB with headroom) fits, the 32B does not.
    // 8 GiB * 0.75 = 6 GiB: the 8B (~5.7 GiB) fits, the 14B does not.
    assert.strictEqual(pick({ gpuResult: apple, totalRamBytes: 16 * GiB }).entry.id, 'qwen3-14b-q4_k_m');
    assert.strictEqual(pick({ gpuResult: apple, totalRamBytes: 8 * GiB }).entry.id, 'qwen3-8b-q4_k_m');
});

test('CPU only: half the RAM, and never larger than the 4B model', () => {
    const cpu = { gpus: [], errors: {} };
    const big = pick({ gpuResult: cpu, totalRamBytes: 128 * GiB });
    assert.strictEqual(big.entry.id, 'qwen3-4b-q4_k_m');
    assert.ok(big.entry.approx_size_bytes <= CPU_MAX_BYTES);
    assert.match(big.reason, /CPU/);
    // 6 GiB: 3 GiB budget, the 4B (~3.3 GiB) does not fit, the 1.7B does.
    assert.strictEqual(pick({ gpuResult: cpu, totalRamBytes: 6 * GiB }).entry.id, 'qwen3-1.7b-q4_k_m');
    // 4 GiB: 2 GiB budget, only the 0.6B fits.
    assert.strictEqual(pick({ gpuResult: cpu, totalRamBytes: 4 * GiB }).entry.id, 'qwen3-0.6b-q4_k_m');
});

test('nothing fits: the smallest recommended model, with a warning', () => {
    const r = pick({ gpuResult: { gpus: [], errors: {} }, totalRamBytes: 512 * MiB });
    assert.strictEqual(r.entry.id, 'qwen3-0.6b-q4_k_m');
    assert.strictEqual(r.fits, false);
    assert.match(r.reason, /may not fit|smallest/i);
});

test('the advice is for what the computer has, not for what happens to be free', () => {
    // A 24 GB GPU with a game open: still the 32B model, and what to do first.
    const busy = pick({ gpuResult: nvidia(24, 2), totalRamBytes: 64 * GiB });
    assert.strictEqual(busy.entry.id, 'qwen3-32b-q4_k_m');
    assert.strictEqual(busy.fits, true);
    assert.match(busy.reason, /This computer has 24\.0 GB of GPU memory/);
    assert.match(busy.now, /Only 2\.0 GB is free right now/);
    assert.match(busy.now, /[Cc]lose other programs/);
    // The same computer with nothing open: the same model, no remark.
    const idle = pick({ gpuResult: nvidia(24, 23), totalRamBytes: 64 * GiB });
    assert.strictEqual(idle.entry.id, busy.entry.id);
    assert.strictEqual(idle.now, '');
    // A tool that does not report free memory gives no remark either.
    const quiet = pick({ gpuResult: { gpus: [{ vendor: 'intel', name: 'A770', unified_memory: false,
        vram_total_mib: 16384, vram_free_mib: -1 }], errors: {} }, totalRamBytes: 32 * GiB });
    assert.strictEqual(quiet.entry.id, 'qwen3-14b-q4_k_m');
    assert.strictEqual(quiet.now, '');
    // On the CPU: free system memory, when it is known.
    const cpu = { gpus: [], errors: {} };
    assert.match(pick({ gpuResult: cpu, totalRamBytes: 16 * GiB, freeRamBytes: 1 * GiB }).now, /Only 1\.0 GB is free right now/);
    assert.strictEqual(pick({ gpuResult: cpu, totalRamBytes: 16 * GiB, freeRamBytes: 12 * GiB }).now, '');
    assert.strictEqual(pick({ gpuResult: cpu, totalRamBytes: 16 * GiB }).now, '');
});

test('some GPU memory is kept for the screen and the engine', () => {
    // 20 GB: the 32B needs about 19.4 GB, more than 20 GB less 1 GB.
    assert.strictEqual(pick({ gpuResult: nvidia(20, 20), totalRamBytes: 64 * GiB }).entry.id, 'qwen3-14b-q4_k_m');
    // Per GPU: 2 x 10 GB leaves 18 GB.
    const two = { gpus: [nvidia(10, 10).gpus[0], nvidia(10, 10).gpus[0]], errors: {} };
    assert.strictEqual(pick({ gpuResult: two, totalRamBytes: 64 * GiB }).entry.id, 'qwen3-14b-q4_k_m');
});

test('every reason is made of whole sentences', () => {
    const apple = { gpus: [{ vendor: 'apple', name: 'M3', unified_memory: true, vram_total_mib: 0, vram_free_mib: -1 }], errors: {} };
    const cpu = { gpus: [], errors: {} };
    const reasons = {
        cpu: pick({ gpuResult: cpu, totalRamBytes: 8 * GiB }).reason,
        tiny: pick({ gpuResult: cpu, totalRamBytes: 512 * MiB }).reason,
        gpu: pick({ gpuResult: nvidia(24, 23), totalRamBytes: 64 * GiB }).reason,
        apple: pick({ gpuResult: apple, totalRamBytes: 18 * GiB }).reason,
    };
    assert.strictEqual(reasons.cpu, 'The largest recommended model that fits: it needs about 3.3 GB. '
        + 'No GPU was found, so it runs on the CPU, in up to 4.0 GB of this computer\'s 8.0 GB of memory.');
    assert.strictEqual(reasons.gpu, 'The largest recommended model that fits: it needs about 19.4 GB. This computer has 24.0 GB of GPU memory.');
    assert.strictEqual(reasons.apple, 'The largest recommended model that fits: it needs about 9.4 GB. This computer has '
        + '13.5 GB of memory for the GPU (shared with the system).');
    assert.match(reasons.tiny, /^Even the smallest model may not fit: it needs about 1\.4 GB\. No GPU was found/);
    for (const [k, r] of Object.entries(reasons)) assert.doesNotMatch(r, /has no GPU was found|: no GPU/, k);
});

test('hardware that cannot be read: the 1.7B model, saying why', () => {
    for (const args of [{ gpuError: 'daemon not running' }, { gpuResult: { gpus: [], errors: { nvidia: 'nvidia-smi failed' } } }]) {
        const r = pick({ totalRamBytes: 16 * GiB, ...args });
        assert.strictEqual(r.entry.id, 'qwen3-1.7b-q4_k_m', JSON.stringify(args));
        assert.match(r.reason, /could not read/i);
    }
});

test('only recommended, pinned entries are ever recommended', () => {
    const only = cat.CATALOG.filter((e) => !e.recommended);
    assert.strictEqual(recommend({ catalog: only, gpuResult: nvidia(80, 80), totalRamBytes: 256 * GiB }).entry, null);
    const unpinned = cat.CATALOG.map((e) => ({ ...e, sha256: null }));
    assert.strictEqual(recommend({ catalog: unpinned, gpuResult: nvidia(80, 80), totalRamBytes: 256 * GiB }).entry, null);
});

test('the hardware summary names the GPUs and memory in GB', () => {
    const s = hardwareSummary({ gpuResult: nvidia(24, 23), totalRamBytes: 64 * GiB });
    assert.match(s.gpu, /RTX/);
    assert.match(s.gpu, /24\.0 GB/);
    assert.strictEqual(s.ram, '64.0 GB');
    assert.match(hardwareSummary({ gpuResult: { gpus: [], errors: {} }, totalRamBytes: 8 * GiB }).gpu, /No GPU/);
    assert.match(hardwareSummary({ gpuError: 'x', totalRamBytes: 8 * GiB }).gpu, /could not be read/);
});

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

test('main.js serves the welcome and remembers that it ran', () => {
    const main = read('main.js');
    assert.match(main, /registerSafe\('first-run-get'/);
    assert.match(main, /registerSafe\('first-run-set'/);
    assert.match(main, /firstRunDone/);
    const preload = read('preload.js');
    assert.match(preload, /firstRunGet: \(\) => ipcRenderer\.invoke\('first-run-get'\)/);
    assert.match(preload, /firstRunSet: \(done\) => ipcRenderer\.invoke\('first-run-set', done\)/);
});

test('the page shows the welcome, and Settings can run it again', () => {
    const page = read('page.js');
    assert.match(page, /async function openWelcome\(/);
    // A wrapper with another name: page.js's functions are page globals, so
    // window.showWelcome = () => showWelcome() would call itself forever.
    assert.match(page, /window\.showWelcome = \(\) => openWelcome\(\)/);
    assert.doesNotMatch(page, /function showWelcome\(/);
    assert.ok(read('page-actions.js').includes("'showWelcome'"));
    assert.match(page, /data-action="showWelcome"/);
    // The download goes through the catalogue path: an id, never a URL.
    assert.match(page, /window\.api\.nodeCatalogDownload\(/);
    assert.ok(JSON.parse(read('package.json')).build.files.includes('first-run.js'));
});

test('the welcome says where questions go, from the mode in force', () => {
    const { welcomeLine } = require('../mode-view');
    const health = (coordinator) => ({ success: true, data: { coordinator } });
    assert.strictEqual(welcomeLine(health({ enrolled: false })),
        '🔴 100% Sovereign AI: your questions and files stay on this computer.');
    // A NODE with a Coordinator may use the organisation's other computers.
    const line = (mode) => welcomeLine(health({ enrolled: true, operational_mode: mode }));
    assert.strictEqual(line('sovereign'), '🔴 100% Sovereign AI, set by your organisation: '
        + 'your questions and files stay on computers your organisation runs.');
    assert.match(line('hybrid'), /^🟡 Hybrid Mode, set by your organisation: .*GPU marketplace/);
    assert.match(line('cloud'), /^🟢 Cloud, set by your organisation: .*GPU marketplace.*outside AI services/);
    for (const m of ['hybrid', 'cloud']) assert.doesNotMatch(line(m), /stay on/);
    // An unknown mode is the strictest one, as everywhere else.
    assert.strictEqual(line('something-new'), line('sovereign'));
    // No answer: no promise about a mode that could not be read.
    for (const none of [null, { success: false, error: 'x' }, { success: true, data: {} }]) {
        assert.match(welcomeLine(none), /could not be read/);
        assert.doesNotMatch(welcomeLine(none), /stay on/);
    }
});

test('the page shows the line it is given and has no mode text of its own', () => {
    const page = read('page.js');
    const welcome = page.slice(page.indexOf('function renderWelcome('), page.indexOf('async function welcomeDownload('));
    assert.doesNotMatch(welcome, /Sovereign/);
    assert.match(welcome, /r\.privacy/);
    assert.match(read('main.js'), /privacy: modeView\.welcomeLine\(/);
});
