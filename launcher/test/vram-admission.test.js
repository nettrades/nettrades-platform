'use strict';
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const va = require('../vram-admission');
const nd = require('../node-daemon');

const GiB = 1024 * 1024 * 1024;
const MiB = 1024 * 1024;
const T = 'c'.repeat(64);

// Fake gpu.Result payloads (shape of nettrades-netsvc/internal/gpu Info).
const nvidia = (totalMiB, freeMiB, extra = {}) => ({ vendor: 'nvidia', index: 0, name: 'RTX', vram_total_mib: totalMiB,
    vram_free_mib: freeMiB, util_percent: 3, temp_c: 40, unified_memory: false, ...extra });
const apple = (freeMiB = -1) => ({ vendor: 'apple', index: 0, name: 'Apple M2', vram_total_mib: 16384,
    vram_free_mib: freeMiB, util_percent: -1, temp_c: -1, unified_memory: true });
const intelIgpu = { vendor: 'intel', index: 0, name: 'UHD 770', vram_total_mib: 0, vram_free_mib: -1, util_percent: -1, temp_c: -1, unified_memory: true };
const result = (...gpus) => ({ gpus });

// ---- estimator ----
test('estimate: weights = file size, required = +1 GiB, minimum = +256 MiB, across sizes', () => {
    const cases = [
        [1, 1], [MiB, 1], [MiB + 1, 2], [0.5 * GiB, 512], [1.04 * GiB, Math.ceil(1.04 * 1024)],
        [4.36 * GiB, Math.ceil(4.36 * 1024)], [8 * GiB, 8192], [14.19 * GiB, Math.ceil(14.19 * 1024)],
        [32 * GiB, 32768], [70 * GiB, 71680], [405 * GiB, 414720],
    ];
    for (const [bytes, weights] of cases) {
        const e = va.estimate(bytes);
        assert.deepStrictEqual(e, { weightsMiB: weights, requiredMiB: weights + 1024, minimumMiB: weights + 256 }, String(bytes));
    }
    for (const bad of [0, -5, NaN, undefined, null, 'x', Infinity]) assert.strictEqual(va.estimate(bad), null, String(bad));
    assert.strictEqual(va.estimate('1073741824').weightsMiB, 1024, 'numeric strings are accepted');
});

test('offload GPUs mirror the daemon rule (apple, or discrete with VRAM)', () => {
    assert.deepStrictEqual(va.offloadGpus([intelIgpu]).length, 0);
    assert.deepStrictEqual(va.offloadGpus([apple()]).length, 1);
    assert.deepStrictEqual(va.offloadGpus([nvidia(16384, 15000), intelIgpu]).length, 1);
    assert.deepStrictEqual(va.offloadGpus(null).length, 0);
});

// ---- the issue's acceptance criteria ----
test('16 GB GPU: a 32 GB model is red and refused with the exact message', () => {
    const r = va.admit({ model: 'big.gguf', sizeBytes: 32 * GiB, gpuResult: result(nvidia(16384, 15800)) });
    assert.strictEqual(r.badge, 'red');
    assert.strictEqual(r.decision, 'refuse');
    assert.strictEqual(r.message, 'This model needs ~33.0 GB; only 15.4 GB free. Close other GPU apps or choose a smaller model.');
});

test('the same model starts only with the explicit override', () => {
    const r = va.admit({ model: 'big.gguf', sizeBytes: 32 * GiB, gpuResult: result(nvidia(16384, 15800)), override: true });
    assert.strictEqual(r.badge, 'red');
    assert.strictEqual(r.decision, 'warn');
    assert.match(r.message, /^This model needs ~33\.0 GB; only 15\.4 GB free\. .*Starting anyway: "Allow models that may not fit" is on\.$/);
});

test('24 GB GPU: an 8 GB model is green and starts', () => {
    const r = va.admit({ model: 'm.gguf', sizeBytes: 8 * GiB, gpuResult: result(nvidia(24576, 23000)) });
    assert.strictEqual(r.badge, 'green');
    assert.strictEqual(r.decision, 'allow');
    assert.strictEqual(r.requiredMiB, 9216);
});

// ---- behaviour asked for in #28 ----
test('plenty of VRAM: allow', () => {
    const r = va.admit({ model: 'a.gguf', sizeBytes: 4.36 * GiB, gpuResult: result(nvidia(24576, 24000)) });
    assert.deepStrictEqual([r.decision, r.badge], ['allow', 'green']);
});

test('amber: weights fit but not the default context: start with a warning', () => {
    // 8 GiB weights: minimum 8448 MiB, required 9216 MiB
    const r = va.admit({ model: 'a.gguf', sizeBytes: 8 * GiB, gpuResult: result(nvidia(12288, 9000)) });
    assert.deepStrictEqual([r.decision, r.badge], ['warn', 'amber']);
    assert.match(r.message, /reduced context/);
});

test('free VRAM < required by a little is red at the boundary, exactly-fits is green', () => {
    const at = (free) => va.admit({ model: 'a.gguf', sizeBytes: 8 * GiB, gpuResult: result(nvidia(16384, free)) }).badge;
    assert.strictEqual(at(9216), 'green');
    assert.strictEqual(at(9215), 'amber');
    assert.strictEqual(at(8448), 'amber');
    assert.strictEqual(at(8447), 'red');
});

test('vram_free_mib == -1: never block; compared with total VRAM and warned', () => {
    const r = va.admit({ model: 'big.gguf', sizeBytes: 32 * GiB, gpuResult: result(nvidia(16384, -1)) });
    assert.strictEqual(r.decision, 'warn');
    assert.strictEqual(r.badge, 'red');
    assert.match(r.message, /not measured/);
    const ok = va.admit({ model: 's.gguf', sizeBytes: 2 * GiB, gpuResult: result(nvidia(16384, -1)) });
    assert.deepStrictEqual([ok.decision, ok.badge], ['allow', 'green']);
});

test('Apple unified memory with no free figure: 75% of total RAM, warn only', () => {
    const ram = 16 * GiB; // budget 12288 MiB
    const fits = va.admit({ model: 'a.gguf', sizeBytes: 8 * GiB, gpuResult: result(apple()), totalRamBytes: ram });
    assert.deepStrictEqual([fits.decision, fits.badge, fits.freeMiB], ['allow', 'green', 12288]);
    const big = va.admit({ model: 'b.gguf', sizeBytes: 32 * GiB, gpuResult: result(apple()), totalRamBytes: ram });
    assert.deepStrictEqual([big.decision, big.badge], ['warn', 'red']);
    assert.match(big.message, /75% of 16\.0 GB unified RAM/);
});

test('Apple with a measured free figure can refuse', () => {
    const r = va.admit({ model: 'b.gguf', sizeBytes: 32 * GiB, gpuResult: result(apple(10000)), totalRamBytes: 16 * GiB });
    assert.strictEqual(r.decision, 'refuse');
});

test('CPU only (no offload GPU): system RAM, never refused', () => {
    const r = va.admit({ model: 'b.gguf', sizeBytes: 32 * GiB, gpuResult: result(intelIgpu), totalRamBytes: 16 * GiB });
    assert.deepStrictEqual([r.decision, r.badge, r.budget.kind], ['warn', 'red', 'cpu']);
    const ok = va.admit({ model: 'a.gguf', sizeBytes: 2 * GiB, gpuResult: result(), totalRamBytes: 16 * GiB });
    assert.deepStrictEqual([ok.decision, ok.badge, ok.budget.kind], ['allow', 'green', 'cpu']);
    assert.strictEqual(ok.message, 'Fits: needs ~3.0 GB of 16.0 GB system RAM (total).', 'CPU mode compares with total RAM: never call it "free"');
});

test('no GPU listed but a vendor tool failed: unknown, allowed', () => {
    const r = va.admit({ model: 'a.gguf', sizeBytes: 32 * GiB, gpuResult: { gpus: [], errors: { nvidia: 'parse error' } }, totalRamBytes: 16 * GiB });
    assert.deepStrictEqual([r.decision, r.badge], ['allow', 'unknown']);
    assert.match(r.message, /nvidia: parse error/);
});

test('two discrete GPUs: free VRAM is summed (llama.cpp splits layers)', () => {
    const g = result(nvidia(12288, 11000), nvidia(12288, 11000, { index: 1 }));
    assert.strictEqual(va.admit({ model: 'a.gguf', sizeBytes: 20 * GiB, gpuResult: g }).badge, 'green');
    // one GPU without a free figure makes the whole budget unmeasured: never refuse
    const g2 = result(nvidia(12288, 1000), nvidia(12288, -1, { index: 1 }));
    assert.notStrictEqual(va.admit({ model: 'a.gguf', sizeBytes: 32 * GiB, gpuResult: g2 }).decision, 'refuse');
});

test('switching models credits the loaded model; the loaded model itself is allowed', () => {
    // 16 GiB card, 8 GiB model loaded (using ~9 GiB): 3 GiB free.
    const g = result(nvidia(16384, 3072));
    const without = va.admit({ model: 'other.gguf', sizeBytes: 10 * GiB, gpuResult: g });
    assert.strictEqual(without.decision, 'refuse');
    const swap = va.admit({ model: 'other.gguf', sizeBytes: 10 * GiB, gpuResult: g, loaded: 'cur.gguf', loadedSizeBytes: 8 * GiB });
    assert.deepStrictEqual([swap.decision, swap.badge, swap.freeMiB], ['allow', 'green', 12288]);
    const same = va.admit({ model: 'cur.gguf', sizeBytes: 8 * GiB, gpuResult: g, loaded: 'cur.gguf', loadedSizeBytes: 8 * GiB });
    assert.strictEqual(same.decision, 'allow');
    assert.strictEqual(same.message, 'Already loaded.');
    // credit never exceeds the card
    const capped = va.admit({ model: 'x.gguf', sizeBytes: 1 * GiB, gpuResult: result(nvidia(16384, 16000)), loaded: 'cur.gguf', loadedSizeBytes: 8 * GiB });
    assert.strictEqual(capped.freeMiB, 16384);
});

test('telemetry failure or unknown size: allow (fail-open)', () => {
    const r = va.admit({ model: 'a.gguf', sizeBytes: 32 * GiB, gpuResult: null, gpuError: 'GET /v1/gpus answered 500' });
    assert.deepStrictEqual([r.decision, r.badge], ['allow', 'unknown']);
    assert.match(r.message, /answered 500/);
    const s = va.admit({ model: 'a.gguf', sizeBytes: undefined, gpuResult: result(nvidia(16384, 100)) });
    assert.deepStrictEqual([s.decision, s.badge], ['allow', 'unknown']);
});

// ---- evaluate(): the real client against a fake daemon ----
function fakeDaemon(routes) {
    // A Map, not routes[req.url]: a request path must never select an
    // inherited property such as "constructor" (CodeQL js/unvalidated-dynamic-method-call).
    const table = new Map(Object.entries(routes));
    return new Promise((resolve) => {
        const srv = http.createServer((req, res) => {
            const h = table.get(req.url);
            if (typeof h !== 'function') { res.statusCode = 404; return res.end('{}'); }
            h(req, res);
        });
        srv.listen(0, '127.0.0.1', () => resolve({ srv, addr: '127.0.0.1:' + srv.address().port }));
    });
}
const json = (status, body, delay = 0) => (req, res) => setTimeout(() => { res.statusCode = status; res.end(JSON.stringify(body)); }, delay);
const modelsBody = { object: 'list', data: [{ id: 'big.gguf', size_bytes: 32 * GiB }, { id: 'small.gguf', size_bytes: 2 * GiB }] };

test('evaluate: refuses a model that does not fit, using /v1/models, /v1/gpus and /health', async () => {
    const { srv, addr } = await fakeDaemon({
        '/health': json(200, { status: 'ok', model: '', engine: { state: 'stopped' } }),
        '/v1/gpus': json(200, result(nvidia(16384, 15800))),
        '/v1/models': json(200, modelsBody),
    });
    try {
        const c = new nd.NodeClient(addr, T);
        const logs = [];
        const r = await va.evaluate(c, 'big.gguf', { log: (l) => logs.push(l) });
        assert.strictEqual(r.decision, 'refuse');
        assert.strictEqual(r.message, 'This model needs ~33.0 GB; only 15.4 GB free. Close other GPU apps or choose a smaller model.');
        assert.ok(logs.some((l) => /big\.gguf: refuse/.test(l)));
        assert.strictEqual((await va.evaluate(c, 'small.gguf')).decision, 'allow');
        const all = await va.evaluateAll(c);
        assert.deepStrictEqual(all.models.map((m) => [m.id, m.badge]), [['big.gguf', 'red'], ['small.gguf', 'green']]);
    } finally { srv.close(); }
});

test('evaluate: /v1/gpus 500 -> allow and log (fail-open)', async () => {
    const { srv, addr } = await fakeDaemon({
        '/health': json(200, { status: 'ok' }),
        '/v1/gpus': json(500, { error: 'boom' }),
        '/v1/models': json(200, modelsBody),
    });
    try {
        const logs = [];
        const r = await va.evaluate(new nd.NodeClient(addr, T), 'big.gguf', { log: (l) => logs.push(l) });
        assert.deepStrictEqual([r.decision, r.badge], ['allow', 'unknown']);
        assert.ok(logs.some((l) => /GET \/v1\/gpus answered 500; allowing big\.gguf \(fail-open\)/.test(l)), logs.join('\n'));
    } finally { srv.close(); }
});

test('evaluate: /v1/gpus timeout -> allow and log (fail-open)', async () => {
    const { srv, addr } = await fakeDaemon({
        '/health': json(200, { status: 'ok' }),
        '/v1/gpus': json(200, result(nvidia(16384, 100)), 1000), // slower than the client timeout
        '/v1/models': json(200, modelsBody),
    });
    try {
        const logs = [];
        const r = await va.evaluate(new nd.NodeClient(addr, T, { timeoutMs: 150 }), 'big.gguf', { log: (l) => logs.push(l) });
        assert.deepStrictEqual([r.decision, r.badge], ['allow', 'unknown']);
        assert.ok(logs.some((l) => /GET \/v1\/gpus failed: .*timed out after 150 ms/.test(l)), logs.join('\n'));
    } finally { srv.close(); }
});

test('evaluate: daemon unreachable -> allow, never throws', async () => {
    const r = await va.evaluate(new nd.NodeClient('127.0.0.1:1', T, { timeoutMs: 200 }), 'big.gguf');
    assert.strictEqual(r.decision, 'allow');
    const all = await va.evaluateAll(new nd.NodeClient('127.0.0.1:1', T, { timeoutMs: 200 }));
    assert.strictEqual(all.ok, false);
});

test('evaluate: /v1/models fails -> size unknown -> allow', async () => {
    const { srv, addr } = await fakeDaemon({
        '/health': json(200, { status: 'ok' }),
        '/v1/gpus': json(200, result(nvidia(16384, 100))),
        '/v1/models': json(500, { error: 'x' }),
    });
    try {
        const r = await va.evaluate(new nd.NodeClient(addr, T), 'big.gguf');
        assert.deepStrictEqual([r.decision, r.badge], ['allow', 'unknown']);
    } finally { srv.close(); }
});

test('evaluate: a model counts as loaded only while llama-server is running', async () => {
    // After a failed load the daemon still reports the model it tried, with the
    // engine crash-looping. That must not make the model "Already loaded" or
    // credit its memory as free.
    let engine = { state: 'backoff', pid: 0, restarts: 3 };
    const { srv, addr } = await fakeDaemon({
        '/health': (req, res) => json(200, { status: 'ok', model: 'big.gguf', engine })(req, res),
        '/v1/gpus': json(200, result(nvidia(16384, 15800))),
        '/v1/models': json(200, modelsBody),
    });
    try {
        const c = new nd.NodeClient(addr, T);
        const failed = await va.evaluate(c, 'big.gguf');
        assert.strictEqual(failed.decision, 'refuse');
        assert.notStrictEqual(failed.message, 'Already loaded.');
        assert.strictEqual((await va.evaluateAll(c)).loaded, '');
        engine = { state: 'running', pid: 42, restarts: 0 };
        const running = await va.evaluate(c, 'big.gguf');
        assert.deepStrictEqual([running.decision, running.message], ['allow', 'Already loaded.']);
        assert.strictEqual((await va.evaluateAll(c)).loaded, 'big.gguf');
    } finally { srv.close(); }
});
