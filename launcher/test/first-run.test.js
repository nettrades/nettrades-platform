'use strict';
// First-run welcome: which model to recommend (#302, part of #296).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const cat = require('../model-catalog');
const { recommend, hasRoom, hardwareSummary, readBytes, READ_LIMIT } = require('../first-run');

const GiB = 1024 ** 3;
const MiB = 1024 ** 2;
const nvidia = (totalGiB, freeGiB) => ({ gpus: [{ vendor: 'nvidia', name: 'RTX', unified_memory: false,
    vram_total_mib: totalGiB * 1024, vram_free_mib: freeGiB * 1024 }], errors: {} });
const pick = (args) => recommend({ catalog: cat.CATALOG, ...args });

const cpu = { gpus: [], errors: {} };
const apple = { gpus: [{ vendor: 'apple', name: 'M4', unified_memory: true, vram_total_mib: 0, vram_free_mib: -1 }], errors: {} };

test('a graphics card gets the best model that fits its memory', () => {
    for (const [gib, id] of [
        [48, 'muse-glimmer-1.5-30b-int4'],
        [24, 'muse-glimmer-1.5-30b-int4'],
        [16, 'gemma-4-26b-a4b-it-qat-q4_0'],
        [12, 'gemma-4-12b-it-qat-q4_0'],
        [8, 'qwen3.5-9b-q4_k_m'],
        // 4.8 GB in all, but 2.2 GB of it is a table that stays in ordinary memory.
        [6, 'gemma-4-e4b-it-qat-q4_0'],
        [4, 'qwen3.5-2b-q4_k_m'],
    ]) {
        const r = pick({ gpuResult: nvidia(gib, gib), totalRamBytes: 32 * GiB });
        assert.strictEqual(r.entry.id, id, `${gib} GB`);
        assert.strictEqual(r.fits, true, `${gib} GB`);
        assert.match(r.reason, /This computer's graphics card has \d+\.0 GB of memory/, `${gib} GB`);
    }
});

test('a Mac gets the best model that fits and answers quickly in shared memory', () => {
    for (const [gib, id] of [
        [48, 'qwen4-35b-a3b-q4_k_m'],
        // The 30B fits 24 GB of 32, but every word it writes reads all 14.6 GB.
        [32, 'gemma-4-26b-a4b-it-qat-q4_0'],
        [24, 'gemma-4-26b-a4b-it-qat-q4_0'],
        [16, 'gemma-4-12b-it-qat-q4_0'],
        [8, 'gemma-4-e4b-it-qat-q4_0'],
    ]) assert.strictEqual(pick({ gpuResult: apple, totalRamBytes: gib * GiB }).entry.id, id, `${gib} GB`);
});

test('without a graphics card: half the memory, and only models that read little for each word', () => {
    for (const [gib, id] of [
        [128, 'qwen4-35b-a3b-q4_k_m'],
        [64, 'gemma-4-26b-a4b-it-qat-q4_0'],
        [32, 'gemma-4-26b-a4b-it-qat-q4_0'],
        [16, 'gemma-4-e4b-it-qat-q4_0'],
        [8, 'qwen3.5-4b-q4_k_m'],
        [6, 'qwen3.5-2b-q4_k_m'],
        [4, 'qwen3.5-0.8b-q4_k_m'],
    ]) {
        const r = pick({ gpuResult: cpu, totalRamBytes: gib * GiB });
        assert.strictEqual(r.entry.id, id, `${gib} GB`);
        assert.ok(readBytes(r.entry) <= READ_LIMIT.cpu, `${gib} GB: ${r.entry.id}`);
        assert.match(r.reason, /runs on the processor/);
    }
    // Computers report a little less than the memory they are sold with.
    for (const [bytes, id] of [[7.6, 'qwen3.5-4b-q4_k_m'], [15.4, 'gemma-4-e4b-it-qat-q4_0'], [31.2, 'gemma-4-26b-a4b-it-qat-q4_0']]) {
        assert.strictEqual(pick({ gpuResult: cpu, totalRamBytes: Math.round(bytes * GiB) }).entry.id, id, `${bytes} GB`);
    }
});

test('the table in the user guide says what the welcome suggests', () => {
    const guide = fs.readFileSync(path.join(__dirname, '..', '..', 'docs', 'user', 'getting-started.md'), 'utf8');
    const rows = [...guide.matchAll(/^\| (Graphics card|Mac|No graphics card)(?: with|,) ([^|]+) \| ([^|]+) \| ([^|]+) \|$/gm)];
    const listed = new Set(rows.map((r) => r[3]));
    assert.deepStrictEqual([...listed].sort(), cat.CATALOG.filter((e) => e.recommended).map((e) => e.name).sort());
    for (const [, kind, sizes, name, maker] of rows) {
        for (const gib of sizes.match(/\d+/g).map(Number)) {
            const { entry } = pick(kind === 'Graphics card' ? { gpuResult: nvidia(gib, gib), totalRamBytes: 32 * GiB }
                : { gpuResult: kind === 'Mac' ? apple : cpu, totalRamBytes: gib * GiB });
            assert.strictEqual(entry.name, name, `${kind}, ${gib} GB`);
            assert.ok(entry.maker.startsWith(`${maker} (`), `${name}: ${maker}`);
        }
    }
});

test('a table that stays in ordinary memory must fit there too', () => {
    // A 6 GB card in a computer with 4 GB: half of 4 GB cannot hold the 2.2 GB table.
    assert.notStrictEqual(pick({ gpuResult: nvidia(6, 6), totalRamBytes: 4 * GiB }).entry.id, 'gemma-4-e4b-it-qat-q4_0');
});

test('nothing fits: the smallest recommended model, with a warning', () => {
    const r = pick({ gpuResult: { gpus: [], errors: {} }, totalRamBytes: 512 * MiB });
    assert.strictEqual(r.entry.id, 'qwen3.5-0.8b-q4_k_m');
    assert.strictEqual(r.fits, false);
    assert.match(r.reason, /may not fit|smallest/i);
});

test('the advice is for what the computer has, not for what happens to be free', () => {
    // A 24 GB GPU with a game open: still the 30B model, and what to do first.
    const busy = pick({ gpuResult: nvidia(24, 2), totalRamBytes: 64 * GiB });
    assert.strictEqual(busy.entry.id, 'muse-glimmer-1.5-30b-int4');
    assert.strictEqual(busy.fits, true);
    assert.match(busy.reason, /This computer's graphics card has 24\.0 GB of memory/);
    assert.match(busy.now, /Only 2\.0 GB is free right now/);
    assert.match(busy.now, /[Cc]lose other programs/);
    // The same computer with nothing open: the same model, no remark.
    const idle = pick({ gpuResult: nvidia(24, 23), totalRamBytes: 64 * GiB });
    assert.strictEqual(idle.entry.id, busy.entry.id);
    assert.strictEqual(idle.now, '');
    // A tool that does not report free memory gives no remark either.
    const quiet = pick({ gpuResult: { gpus: [{ vendor: 'intel', name: 'A770', unified_memory: false,
        vram_total_mib: 16384, vram_free_mib: -1 }], errors: {} }, totalRamBytes: 32 * GiB });
    assert.strictEqual(quiet.entry.id, 'gemma-4-26b-a4b-it-qat-q4_0');
    assert.strictEqual(quiet.now, '');
    // On the CPU: free system memory, when it is known.
    assert.match(pick({ gpuResult: cpu, totalRamBytes: 16 * GiB, freeRamBytes: 1 * GiB }).now, /Only 1\.0 GB is free right now/);
    assert.strictEqual(pick({ gpuResult: cpu, totalRamBytes: 16 * GiB, freeRamBytes: 12 * GiB }).now, '');
    assert.strictEqual(pick({ gpuResult: cpu, totalRamBytes: 16 * GiB }).now, '');
});

test('some graphics memory is kept for the screen and the engine', () => {
    // 16 GB: the 30B needs about 15.6 GB, more than 16 GB less 1 GB.
    assert.strictEqual(pick({ gpuResult: nvidia(16, 16), totalRamBytes: 64 * GiB }).entry.id, 'gemma-4-26b-a4b-it-qat-q4_0');
    // Per GPU: 2 x 8 GB leaves 14 GB, and the 26B needs about 14.4 GB.
    const two = { gpus: [nvidia(8, 8).gpus[0], nvidia(8, 8).gpus[0]], errors: {} };
    const pair = pick({ gpuResult: two, totalRamBytes: 64 * GiB });
    assert.strictEqual(pair.entry.id, 'gemma-4-12b-it-qat-q4_0');
    assert.match(pair.reason, /This computer's 2 graphics cards have 16\.0 GB of memory\./);
});

test('every reason is made of whole sentences', () => {
    const reasons = {
        cpu: pick({ gpuResult: cpu, totalRamBytes: 8 * GiB }).reason,
        tiny: pick({ gpuResult: cpu, totalRamBytes: 512 * MiB }).reason,
        gpu: pick({ gpuResult: nvidia(24, 23), totalRamBytes: 64 * GiB }).reason,
        apple: pick({ gpuResult: apple, totalRamBytes: 18 * GiB }).reason,
    };
    assert.strictEqual(reasons.cpu, 'The best of our recommended models for this computer: it needs about 3.6 GB. '
        + 'No graphics card was found, so it runs on the processor, in up to 4.0 GB of this computer\'s 8.0 GB of memory.');
    assert.strictEqual(reasons.gpu, 'The best of our recommended models for this computer: it needs about 15.6 GB. '
        + 'This computer\'s graphics card has 24.0 GB of memory.');
    assert.strictEqual(reasons.apple, 'The best of our recommended models for this computer: it needs about 7.5 GB. '
        + 'This computer can use 13.5 GB of its memory for models.');
    assert.match(reasons.tiny, /^Even the smallest model may not fit: it needs about 1\.5 GB\. No graphics card was found/);
    for (const [k, r] of Object.entries(reasons)) assert.doesNotMatch(r, /has no graphics card was found|: no graphics|\.\.|  /, k);
});

test('hardware that cannot be read: a small model, saying why', () => {
    for (const args of [{ gpuError: 'daemon not running' }, { gpuResult: { gpus: [], errors: { nvidia: 'nvidia-smi failed' } } }]) {
        const r = pick({ totalRamBytes: 16 * GiB, ...args });
        assert.strictEqual(r.entry.id, 'qwen3.5-2b-q4_k_m', JSON.stringify(args));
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
    // One that is there and can't be used (#934) is said so, and the model is the one for the processor.
    const unused = { gpus: [], unused: true, errors: {} };
    assert.match(hardwareSummary({ gpuResult: unused, totalRamBytes: 8 * GiB }).gpu, /^it can't be used now, so models run on the processor$/);
    assert.strictEqual(pick({ gpuResult: unused, totalRamBytes: 32 * GiB }).entry.id, pick({ gpuResult: cpu, totalRamBytes: 32 * GiB }).entry.id);
    assert.match(hardwareSummary({ gpuResult: { gpus: [], errors: {} }, totalRamBytes: 8 * GiB }).gpu, /^none found, so models run on the processor$/);
    assert.match(hardwareSummary({ gpuError: 'x', totalRamBytes: 8 * GiB }).gpu, /could not be read/);
});

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

test('main.js serves the welcome and remembers that it ran', () => {
    const main = require('./page-source').mainSource();
    assert.match(main, /registerSafe\('first-run-get'/);
    assert.match(main, /registerSafe\('first-run-set'/);
    assert.match(main, /firstRunDone/);
    const preload = read('preload.js');
    assert.ok(require('./page-source').offers('firstRunGet', 'first-run-get'));
    assert.ok(require('./page-source').offers('firstRunSet', 'first-run-set'));
});

test('the page shows the welcome, and Settings can run it again', () => {
    const welcome = read('page/welcome.js');
    assert.match(read('page/start.js'), /\n    offerWelcome\(\);/);
    assert.match(welcome, /if \(r\.success && r\.done === false\) showWelcome\(r\);/);
    assert.match(read('page/settings.js'), /action\('Show the welcome', \(\) => showWelcome\(\)\)/);
    // The download goes through the catalogue path: an id, never a URL.
    assert.match(welcome, /modelStore\.download\(ModelsStore\.itemOf\(entry\), site\.value\)/);
    assert.match(read('models-store.js'), /item\.entry \? await call\('nodeCatalogDownload', item\.entry, site\)/);
    const { itemOf } = require('../models-store');
    for (const e of cat.CATALOG) {
        const item = itemOf(e);
        assert.strictEqual(item.entry, e.id);
        assert.doesNotMatch(JSON.stringify(item), /https?:/, e.id);
    }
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

test('the welcome shows the line it is given and has no mode text of its own', () => {
    const welcome = read('page/welcome.js');
    assert.doesNotMatch(welcome, /Sovereign|stays? on/);
    assert.match(welcome, /r\.privacy && h\('p', \{\}, r\.privacy\)/);
    assert.match(require('./page-source').mainSource(), /privacy: modeView\.welcomeLine\(/);
});

test('a model that the drive has no room for is not the one to recommend', () => {
    const on = (freeGiB) => pick({ gpuResult: nvidia(16, 16), totalRamBytes: 64 * GiB, freeDiskBytes: freeGiB * GiB });
    assert.strictEqual(on(100).entry.id, 'gemma-4-26b-a4b-it-qat-q4_0');
    const less = on(9.4);
    assert.strictEqual(less.entry.id, 'gemma-4-12b-it-qat-q4_0');
    assert.strictEqual(less.fits, true);
    assert.match(less.reason, /^The best one that there is room for\. The drive for models has 9\.4 GB free\. .*Gemma 4 26B A4B, a download of 13\.\d GB\.$/);
    const none = on(0.5);
    assert.strictEqual(none.fits, false);
    assert.match(none.reason, /too little room for a model\..*make room first/);
    // Not known: it doesn't count.
    for (const freeDiskBytes of [undefined, -1]) {
        assert.strictEqual(pick({ gpuResult: nvidia(16, 16), totalRamBytes: 64 * GiB, freeDiskBytes }).entry.id, 'gemma-4-26b-a4b-it-qat-q4_0');
    }
});

test('a download leaves 1 GB on the drive', () => {
    assert.strictEqual(hasRoom(4 * GiB, 5 * GiB), true);
    assert.strictEqual(hasRoom(4 * GiB, 5 * GiB - 1), false);
    assert.strictEqual(hasRoom(4 * GiB, -1), true);
    assert.strictEqual(hasRoom(undefined, 5), true);
});

// The NODE program recommends a model too, on a computer without a screen
// ("nettrades-node get"). Its test reads the same computers and models.
test('the NODE program recommends what the Launcher recommends', () => {
    const choices = require('../../nettrades-node/internal/catalog/testdata/choices.json');
    assert.ok(choices.length >= 10);
    for (const c of choices) {
        const r = recommend({ catalog: cat.CATALOG, gpuResult: c.gpus, totalRamBytes: c.ram_gb * 1024 ** 3 });
        assert.deepEqual([r.entry.docker.model, r.fits], [c.model, c.fits], c.computer);
    }
});
