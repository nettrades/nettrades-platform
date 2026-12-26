'use strict';
const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const g = require('../compose-gpu');

const runner = ({ smi = true, runtimes = '{"runc":{},"nvidia":{}}' } = {}) => (cmd) => {
    if (cmd === 'nvidia-smi') { if (!smi) throw new Error('no driver'); return ''; }
    if (cmd === 'docker') return runtimes;
    throw new Error('unexpected ' + cmd);
};

test('GPU requires BOTH the NVIDIA driver and a Docker nvidia runtime', () => {
    assert.strictEqual(g.createGpuDetector({ run: runner() })(), true);
    assert.strictEqual(g.createGpuDetector({ run: runner({ smi: false }) })(), false);
    // driver present but Docker has no nvidia runtime: the overlay would make `compose up` fail
    assert.strictEqual(g.createGpuDetector({ run: runner({ runtimes: '{"runc":{}}' }) })(), false);
});

test('docker unavailable means CPU, never an exception', () => {
    const run = (cmd) => { if (cmd === 'docker') throw new Error('ENOENT'); return ''; };
    assert.strictEqual(g.createGpuDetector({ run })(), false);
});

test('result is cached for the TTL, then re-evaluated', () => {
    let calls = 0, t = 1000;
    const run = (cmd) => { if (cmd === 'nvidia-smi') calls++; return '{"nvidia":{}}'; };
    const detect = g.createGpuDetector({ run, now: () => t });
    detect(); detect();
    assert.strictEqual(calls, 1);
    t += g.TTL_MS + 1;
    detect();
    assert.strictEqual(calls, 2);
});

test('overlay file is appended only on GPU hosts and only if it exists', () => {
    const base = { composeFile: '/d/docker-compose.yaml', gpuFile: '/d/docker-compose.gpu.yaml' };
    // A checkout of the source code has no release file.
    const checkout = (file) => !file.endsWith('docker-compose.release.yaml');
    assert.deepStrictEqual(g.composeFileArgs({ ...base, gpu: false, exists: checkout }),
        ['-f', '/d/docker-compose.yaml']);
    assert.deepStrictEqual(g.composeFileArgs({ ...base, gpu: true, exists: checkout }),
        ['-f', '/d/docker-compose.yaml', '-f', '/d/docker-compose.gpu.yaml']);
    // An installed release says last which images its own services have.
    const release = path.join('/d', 'docker-compose.release.yaml');
    assert.deepStrictEqual(g.composeFileArgs({ ...base, gpu: true, exists: () => true }),
        ['-f', '/d/docker-compose.yaml', '-f', '/d/docker-compose.gpu.yaml', '-f', release]);
    assert.deepStrictEqual(g.composeFileArgs({ ...base, gpu: false, exists: () => true }),
        ['-f', '/d/docker-compose.yaml', '-f', release]);
    assert.deepStrictEqual(g.composeFileArgs({ ...base, gpu: true, exists: () => false }),
        ['-f', '/d/docker-compose.yaml']);
});

test('env defaults follow the GPU state and explicit user values win', () => {
    const cpu = g.composeEnv({ gpu: false, env: {} });
    assert.strictEqual(cpu.LLAMA_N_GPU_LAYERS, '0');
    // The compose files say which image and which version, not the Launcher.
    assert.ok(!('LLAMA_CPP_IMAGE' in cpu) && !('LLAMA_ASR_IMAGE' in cpu));
    const gpu = g.composeEnv({ gpu: true, env: {} });
    assert.strictEqual(gpu.LLAMA_N_GPU_LAYERS, '99');
    assert.ok(!('LLAMA_CPP_IMAGE' in gpu) && !('LLAMA_ASR_IMAGE' in gpu));
    const user = g.composeEnv({ gpu: true, env: { LLAMA_N_GPU_LAYERS: '20', LLAMA_CPP_IMAGE: 'x:y', KEEP: '1' } });
    assert.strictEqual(user.LLAMA_N_GPU_LAYERS, '20');
    assert.strictEqual(user.LLAMA_CPP_IMAGE, 'x:y');
    assert.strictEqual(user.KEEP, '1');
});
