'use strict';
/**
 * GPU-aware docker compose arguments for the Launcher.
 *
 * The setup scripts pick `docker-compose.gpu.yaml` on NVIDIA hosts, but the
 * Launcher invoked `docker compose -f docker-compose.yaml` only.  On a GPU host
 * that makes any Launcher-driven start/restart recreate llama-cpp from the
 * CPU image with `-ngl 0`, silently dropping the GPU.  This module applies the
 * same rule the scripts use (scripts/lib/compose-gpu.sh): NVIDIA driver AND a
 * Docker `nvidia` runtime.
 */
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const TTL_MS = 60 * 1000;

function createGpuDetector({ run = execFileSync, now = Date.now } = {}) {
    let cache = null;
    return function gpuUsableForDocker() {
        const t = now();
        if (cache && t - cache.t < TTL_MS) return cache.v;
        let v = false;
        try {
            run('nvidia-smi', [], { stdio: 'ignore', timeout: 5000 });
            const out = run('docker', ['info', '--format', '{{json .Runtimes}}'],
                { encoding: 'utf8', timeout: 8000, stdio: ['ignore', 'pipe', 'ignore'] });
            v = /nvidia/i.test(String(out));
        } catch (_) {
            v = false;
        }
        cache = { t, v };
        return v;
    };
}

/**
 * ['-f', base], plus ['-f', overlay] when the host can run GPU containers,
 * plus the images of an installed release (docker-compose.release.yaml).
 */
function composeFileArgs({ composeFile, gpuFile, gpu, exists = fs.existsSync }) {
    const args = ['-f', composeFile];
    if (gpu && exists(gpuFile)) args.push('-f', gpuFile);
    const releaseFile = path.join(path.dirname(composeFile), 'docker-compose.release.yaml');
    if (exists(releaseFile)) args.push('-f', releaseFile);
    return args;
}

/**
 * Process env with the number of layers on the GPU; the person's own value
 * wins. The images and their versions stand in the compose files only.
 */
function composeEnv({ gpu, env = process.env }) {
    return {
        ...env,
        LLAMA_N_GPU_LAYERS: env.LLAMA_N_GPU_LAYERS || (gpu ? '99' : '0'),
    };
}

module.exports = { createGpuDetector, composeFileArgs, composeEnv, TTL_MS };
