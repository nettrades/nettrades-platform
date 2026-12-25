'use strict';
// Whether a model suits this computer, in words (model-fit.js).
const test = require('node:test');
const assert = require('node:assert');
const cat = require('../model-catalog');
const fit = require('../model-fit');
const { recommend } = require('../first-run');

const GiB = 1024 ** 3;
const card = (gib, freeGib = gib) => ({ gpus: [{ vendor: 'nvidia', name: 'RTX', unified_memory: false, vram_total_mib: gib * 1024, vram_free_mib: freeGib * 1024 }], errors: {} });
const none = { gpus: [], errors: {} };
const laptop = { gpus: [{ vendor: 'intel', name: 'Iris Xe', unified_memory: true, vram_total_mib: 0, vram_free_mib: -1 }], errors: {} };
const apple = { gpus: [{ vendor: 'apple', name: 'M4', unified_memory: true, vram_total_mib: 0, vram_free_mib: -1 }], errors: {} };
const at = (gpuResult, ramGib) => ({ gpuResult, totalRamBytes: ramGib * GiB });
const level = (entry, computer) => fit.suit(entry, computer).level;
const dense = (gib) => ({ approx_size_bytes: gib * GiB });
const experts = (gib, readGib) => ({ approx_size_bytes: gib * GiB, read_bytes: readGib * GiB });

test('a graphics card: what fits on it runs well', () => {
    assert.strictEqual(level(dense(14), at(card(16), 32)), 'well');
    assert.strictEqual(level(dense(4), at(card(8), 16)), 'well');
});

test('a little too large for the card is still quick, much too large is slow', () => {
    // 16 GB card: 15 GB for the model. 17 GB needed: 2 GB are read from ordinary memory for each word.
    assert.strictEqual(level(dense(16), at(card(16), 32)), 'well');
    // 24 GB needed: 9 GB from ordinary memory.
    assert.strictEqual(level(dense(23), at(card(16), 32)), 'slow');
});

test('a mixture of experts beside the card stays quick, because it reads little for each word', () => {
    assert.strictEqual(level(experts(23, 3), at(card(16), 32)), 'well');
    assert.strictEqual(level(experts(14, 2.3), at(card(8), 32)), 'well');
});

test('a table inside the file needs ordinary memory, also with a graphics card', () => {
    const entry = { approx_size_bytes: 6 * GiB, table_bytes: 3 * GiB };
    assert.strictEqual(level(entry, at(card(6), 16)), 'well');
    // 4 GB of memory: 3 GB for the table is more than half of it, and all but what the daemon keeps free.
    assert.strictEqual(level(entry, at(card(6), 4)), 'large');
});

test('no graphics card: half of the memory is comfortable, all but 4 GB is possible', () => {
    assert.strictEqual(level(experts(13.4, 2.3), at(none, 32)), 'well');
    assert.strictEqual(level(experts(13.4, 2.3), at(none, 24)), 'tight');
    assert.strictEqual(level(experts(13.4, 2.3), at(none, 16)), 'large');
    // Every word reads the whole model: more than 3 GB of it is slow.
    assert.strictEqual(level(dense(2.5), at(none, 16)), 'well');
    assert.strictEqual(level(dense(6), at(none, 32)), 'slow');
});

test('a Mac: three quarters of its memory, which is quicker than ordinary memory', () => {
    assert.strictEqual(level(dense(6.5), at(apple, 16)), 'well');
    assert.strictEqual(level(dense(14.6), at(apple, 32)), 'slow');
    assert.strictEqual(level(experts(13.4, 2.3), at(apple, 24)), 'well');
    assert.strictEqual(level(dense(12), at(apple, 16)), 'large');
});

test('what happens to be free now does not matter', () => {
    assert.deepStrictEqual(fit.suit(dense(14), at(card(16, 1), 32)), fit.suit(dense(14), at(card(16, 16), 32)));
});

test('each answer has its sentence, and the figures', () => {
    assert.deepStrictEqual(fit.suit(dense(14), at(card(16), 32)), {
        level: 'well', text: 'Runs well on this computer',
        memory: 'It needs about 15.0 GB. This computer\'s graphics card has 16.0 GB of memory.',
    });
    assert.match(fit.suit(dense(2), at(none, 16)).memory, /No graphics card was found, so it runs on the processor, in up to 8\.0 GB of this computer's 16\.0 GB of memory\.$/);
    assert.match(fit.suit(dense(2), at(laptop, 16)).memory, /The graphics card in this computer has no memory of its own, so it runs on the processor, in up to 8\.0 GB/);
    for (const text of Object.values(fit.LEVELS)) assert.match(text, /^[A-Z][^.]+$/);
});

test('hardware that cannot be read is said, never guessed', () => {
    for (const computer of [{ gpuError: 'the NODE did not answer', totalRamBytes: 16 * GiB }, { gpuResult: { gpus: [], errors: { nvidia: 'nvidia-smi failed' } }, totalRamBytes: 16 * GiB }, {}]) {
        const s = fit.suit(dense(1), computer);
        assert.strictEqual(s.level, 'unknown');
        assert.match(s.memory, /could not be read/);
    }
    assert.strictEqual(level({}, at(card(16), 32)), 'unknown');
});

test('what the welcome recommends runs well', () => {
    for (const [gpuResult, sizes] of [[card, [4, 6, 8, 12, 16, 24, 48]], [() => apple, [8, 16, 24, 32, 48, 64]], [() => none, [4, 8, 16, 32, 64, 128]]]) {
        for (const gib of sizes) {
            const computer = { gpuResult: gpuResult(gib), totalRamBytes: (gpuResult === card ? 32 : gib) * GiB };
            const { entry } = recommend({ catalog: cat.CATALOG, ...computer });
            assert.strictEqual(level(entry, computer), 'well', `${entry.name}, ${gib} GB`);
        }
    }
});

test('the part a mixture of experts reads is in its name', () => {
    assert.strictEqual(fit.shareRead('Qwen3-30B-A3B-Instruct-Q4_K_M.gguf'), 0.1);
    assert.strictEqual(fit.shareRead('Mixtral-8x7B-Instruct-v0.1.Q4_K_M.gguf'), 0.25);
    for (const name of ['Llama-3.2-3B-Instruct-Q4_K_M.gguf', 'gemma-4-E4B_q4_0-it.gguf', 'model.gguf', '']) assert.strictEqual(fit.shareRead(name), 1, name);
    const f = fit.asEntry({ filename: 'Qwen3-30B-A3B-Q4_K_M.gguf', size_bytes: 10 * GiB });
    assert.deepStrictEqual(f, { approx_size_bytes: 10 * GiB, read_bytes: GiB });
});

test('the version to offer first: the best quality that runs well, from 4 to 8 bits', () => {
    const versions = [['Q2_K', 3], ['Q3_K_M', 4], ['Q4_K_M', 5], ['Q5_K_M', 6], ['Q6_K', 7], ['Q8_0', 9], ['BF16', 17]];
    const files = (computer) => versions.map(([quant, gib]) => {
        const f = { filename: `Model-9B-${quant}.gguf`, size_bytes: gib * GiB, quant };
        return { ...f, suit: fit.suit(fit.asEntry(f), computer) };
    });
    const pick = (computer) => (fit.best(files(computer)) || {}).quant || null;
    assert.strictEqual(pick(at(card(24), 32)), 'Q8_0'); // BF16 runs well too, and nobody can tell the difference
    assert.strictEqual(pick(at(card(6), 32)), 'Q6_K'); // 5 GB on the card, 3 GB beside it
    assert.strictEqual(pick(at(none, 64)), 'Q2_K'); // the only one a processor answers with quickly
    // Everything is slow: the smallest that isn't clearly weaker.
    assert.strictEqual(fit.best(files(at(none, 64)).filter((f) => f.quant !== 'Q2_K')).quant, 'Q4_K_M');
    assert.strictEqual(pick(at(none, 4)), null);
    // A version whose name says nothing is offered when there is no other.
    const plain = { filename: 'gpt-oss-20b-mxfp4.gguf', size_bytes: 12 * GiB, quant: null, suit: { level: 'well' } };
    assert.strictEqual(fit.best([plain]), plain);
    assert.strictEqual(fit.best([]), null);
});

test('a model has a name a person can read', () => {
    for (const [file, name] of [
        ['Qwen3.5-2B-Q4_K_M.gguf', 'Qwen3.5 2B'], // ours
        ['gemma-4-26B_q4_0-it.gguf', 'Gemma 4 26B A4B'], // ours, with another file name
        ['Llama-3.2-3B-Instruct-Q4_K_M.gguf', 'Llama 3.2 3B Instruct'],
        ['Qwen3-30B-A3B-UD-Q4_K_XL.gguf', 'Qwen3 30B A3B'],
        ['Phi-4-mini-instruct.Q8_0.gguf', 'Phi 4 mini instruct'],
        ['my_model.gguf', 'my model'],
        ['Q4_K_M.gguf', 'Q4_K_M'],
    ]) assert.strictEqual(cat.nameOf(file), name, file);
    const e = cat.CATALOG[0];
    assert.strictEqual(cat.byFile(e.filename), e);
    assert.strictEqual(cat.byFile(e.filename, e.sha256), e);
    assert.strictEqual(cat.byFile(e.filename, '0'.repeat(64)), null);
    assert.strictEqual(cat.byFile('other.gguf'), null);
});
