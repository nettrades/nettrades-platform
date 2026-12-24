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
