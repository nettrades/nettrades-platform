'use strict';
// #28 / #102: the Launcher shows the NODE daemon's memory check
// (GET /v1/models/fit) for downloaded models, and falls back to its own
// estimate only when the daemon can't answer (an older daemon, or an
// error). "Allow models that may not fit" switches the daemon's check off.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const va = require('../vram-admission');
const nd = require('../node-daemon');

const GiB = 1024 * 1024 * 1024;

const daemonResult = (verdict, extra = {}) => ({
    verdict, setting: 'balanced', reason: extra.reason || '',
    needed_bytes: 6 * GiB, available_bytes: 5 * GiB, gpus: [{ name: 'nvidia GPU 0 (RTX)', free_mib: 3072 }],
    reserve_mib: 1024, system_free_bytes: 4 * GiB, system_allowance_bytes: 3 * GiB, ...extra,
});

// A fake NodeClient: health, gpus and models as the estimate needs them,
// and fit answering from `fits` (a function of the model, or an error).
function client({ fits, models = ['a.gguf', 'b.gguf'] } = {}) {
    const asked = [];
    return {
        asked,
        health: async () => ({ status: 200, json: { status: 'ok', model: '', engine: { state: 'stopped' } } }),
        gpus: async () => ({ status: 200, json: { gpus: [{ vendor: 'nvidia', index: 0, name: 'RTX', vram_total_mib: 16384,
            vram_free_mib: 12000, unified_memory: false }] } }),
        models: async () => ({ status: 200, json: { data: models.map((id) => ({ id, size_bytes: 2 * GiB })) } }),
        fit: async (m) => { asked.push(m); return fits(m); },
    };
}

test('the daemon\'s verdict is what the Launcher shows', () => {
    const cases = [
        ['fits', 'allow', 'green'],
        ['shorter_context', 'warn', 'amber'],
        ['refused', 'refuse', 'red'],
        ['not_checked', 'allow', 'unknown'],
    ];
    for (const [verdict, decision, badge] of cases) {
        const r = va.fromDaemon(daemonResult(verdict, { reason: 'why ' + verdict }));
        assert.strictEqual(r.decision, decision, verdict);
        assert.strictEqual(r.badge, badge, verdict);
        assert.strictEqual(r.source, 'daemon', verdict);
        assert.ok(r.message.length > 0, verdict);
        assert.strictEqual(r.requiredMiB, 6 * 1024, verdict);
        assert.strictEqual(r.freeMiB, 5 * 1024, verdict);
    }
    assert.match(va.fromDaemon(daemonResult('refused', { reason: 'needs 6.0 GiB' })).message, /needs 6\.0 GiB/i);
    assert.match(va.fromDaemon(daemonResult('fits')).message, /6\.0 GB.*5\.0 GB/);
});

test('a switched-off check says how it was switched off', () => {
    const r = va.fromDaemon(daemonResult('not_checked', { setting: 'off', reason: 'the memory check is switched off' }));
    assert.strictEqual(r.decision, 'allow');
    assert.match(r.message, /Allow models that may not fit/);
});

test('evaluate asks the daemon, and falls back to the estimate when it can\'t answer', async () => {
    const c = client({ fits: async () => ({ status: 200, json: daemonResult('refused', { reason: 'no room' }) }) });
    const r = await va.evaluate(c, 'a.gguf', {});
    assert.deepStrictEqual(c.asked, ['a.gguf']);
    assert.strictEqual(r.decision, 'refuse');
    assert.strictEqual(r.source, 'daemon');

    for (const fits of [async () => ({ status: 404, json: { error: { message: 'no such endpoint' } } }),
        async () => { throw new Error('connection refused'); }]) {
        const f = await va.evaluate(client({ fits }), 'a.gguf', {});
        assert.strictEqual(f.source, 'estimate');
        assert.strictEqual(f.badge, 'green'); // 2 GiB in 12000 MiB free
    }
});

test('the Models tab badges come from the daemon for every downloaded model', async () => {
    const c = client({ fits: async (m) => ({ status: 200, json: daemonResult(m === 'a.gguf' ? 'fits' : 'refused') }) });
    const r = await va.evaluateAll(c, {});
    assert.ok(r.ok);
    assert.deepStrictEqual(c.asked.sort(), ['a.gguf', 'b.gguf']);
    assert.deepStrictEqual(r.models.map((x) => [x.id, x.badge, x.source]), [['a.gguf', 'green', 'daemon'], ['b.gguf', 'red', 'daemon']]);
});

test('catalogue entries use the daemon once downloaded, the estimate before', async () => {
    const c = client({ fits: async () => ({ status: 200, json: daemonResult('shorter_context', { reason: 'shorter' }) }) });
    const out = await va.evaluateCatalog(c, [
        { id: 'one', filename: 'a.gguf', approx_size_bytes: 2 * GiB },
        { id: 'two', filename: 'z.gguf', approx_size_bytes: 2 * GiB },
    ], {});
    const byId = Object.fromEntries(out.map((x) => [x.id, x]));
    assert.strictEqual(byId.one.source, 'daemon');
    assert.strictEqual(byId.one.badge, 'amber');
    assert.strictEqual(byId.one.downloaded, true);
    assert.strictEqual(byId.two.source, 'estimate');
    assert.strictEqual(byId.two.downloaded, false);
    assert.deepStrictEqual(c.asked, ['a.gguf']);
});

test('NodeClient.fit asks GET /v1/models/fit with the model in the query', async () => {
    let seen;
    const httpImpl = {
        request(opts, cb) {
            seen = opts;
            const { EventEmitter } = require('node:events');
            const req = new EventEmitter();
            req.setTimeout = () => {}; req.end = () => {
                const res = new EventEmitter(); res.statusCode = 200; res.headers = {};
                res.setEncoding = () => {};
                cb(res); res.emit('data', JSON.stringify(daemonResult('fits'))); res.emit('end'); req.emit('close');
            };
            req.write = () => {}; req.destroy = () => {};
            return req;
        },
    };
    const c = new nd.NodeClient('127.0.0.1:1', 't'.repeat(64), { httpImpl });
    const r = await c.fit('my model.gguf');
    assert.strictEqual(seen.method, 'GET');
    assert.strictEqual(seen.path, '/v1/models/fit?model=my%20model.gguf');
    assert.strictEqual(r.json.verdict, 'fits');
});

test('the override switches the daemon\'s memory check off, and back', () => {
    const main = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
    const start = main.indexOf("registerSafe('node-admission-settings-set'");
    assert.ok(start > 0);
    const handler = main.slice(start, main.indexOf('\n});', start));
    assert.match(handler, /policySet\(\{\s*memory_check:\s*settings\.allowOversizedModels \? 'off' : null\s*\}\)/);
    assert.match(handler, /409/, 'an organisation that requires the check is reported');
    // The gate brings an older override into the daemon before it checks.
    const gate = main.slice(main.indexOf('async function nodeAdmissionGate'), main.indexOf("registerSafe('node-model-admission'"));
    assert.match(gate, /syncOverrideToDaemon\(/);
});
