'use strict';
// scripts/download-model.sh (#314): the same sites and pinned SHA-256 as
// model-catalog.js, and a SHA-256 check after every download. The download
// tools are replaced by stand-ins on PATH; nothing is sent to the network.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const cat = require('../model-catalog');

const SCRIPT = path.join(__dirname, '..', '..', 'scripts', 'download-model.sh');
// The small model the staging test installs; not in the Launcher's catalogue.
const HF = 'https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/50968a4468ef4233ed78cd7c3de230dd1d61a56b/Qwen3-0.6B-Q4_K_M.gguf';
const MS = 'https://www.modelscope.cn/models/unsloth/Qwen3-0.6B-GGUF/resolve/6091bc857fe0dffa19c581a7ccc7def1b126ff54/Qwen3-0.6B-Q4_K_M.gguf';

function run(args, env = {}) {
    return spawnSync('bash', [SCRIPT, ...args], { encoding: 'utf8', timeout: 30000, env: { ...process.env, ...env } });
}

const ggufEntries = cat.CATALOG.filter((e) => e.docker && e.docker.format === 'gguf');

test('--print-sources: every catalogue model, both sites, the catalogue SHA-256, Hugging Face first', () => {
    assert.ok(ggufEntries.length >= 8);
    for (const e of ggufEntries) {
        const r = run(['--model', e.docker.model, '--print-sources']);
        assert.strictEqual(r.status, 0, `${e.id}: ${r.stderr}${r.stdout}`);
        const lines = r.stdout.trim().split('\n').map((l) => l.split(' '));
        assert.deepStrictEqual(lines.map(([u]) => u), e.sources.map((s) => s.url), e.id);
        for (const [, sha] of lines) assert.strictEqual(sha, e.sha256, e.id);
    }
});

test('--site modelscope puts ModelScope first; an unknown site is refused', () => {
    const r = run(['--model', 'qwen3-0.6b', '--site', 'modelscope', '--print-sources']);
    assert.strictEqual(r.status, 0, r.stderr + r.stdout);
    assert.deepStrictEqual(r.stdout.trim().split('\n').map((l) => l.split(' ')[0]), [MS, HF]);
    const env = run(['--model', 'qwen3-0.6b', '--print-sources'], { MODEL_SITE: 'modelscope' });
    assert.deepStrictEqual(env.stdout.trim().split('\n').map((l) => l.split(' ')[0]), [MS, HF]);
    const bad = run(['--model', 'qwen3-0.6b', '--site', 'elsewhere', '--print-sources']);
    assert.notStrictEqual(bad.status, 0);
    assert.match(bad.stdout + bad.stderr, /Unknown site/);
});

test('a speech model has two files, each with its own pinned SHA-256, from the sites that have it', () => {
    const models = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'deploy', 'docker', 'speech-models.json'), 'utf8'));
    for (const m of models) {
        const r = run(['--model', m.id, '--print-sources']);
        assert.strictEqual(r.status, 0, r.stderr + r.stdout);
        const at = { huggingface: 'https://huggingface.co', modelscope: 'https://www.modelscope.cn/models' };
        const wanted = [m.model, m.projector].flatMap((f) => Object.keys(at).filter((s) => m.commits[s])
            .map((s) => `${at[s]}/${m.repo}/resolve/${m.commits[s]}/${f.filename} ${f.sha256}`));
        assert.deepStrictEqual(r.stdout.trim().split('\n'), wanted);
    }
    const other = run(['--model', models[0].id, '--format', 'hf', '--print-sources']);
    assert.strictEqual(other.status, 1);
    assert.match(other.stdout, /only --format gguf/);
});

test('a name that is not in the table is refused, an empty one too', () => {
    for (const name of ['', ' ', 'no-such-model', 'qwen3.5', 'google/gemma-4-12B-it', '|']) {
        const r = run(['--model', name, '--print-sources']);
        assert.strictEqual(r.status, 1, `${JSON.stringify(name)}: ${r.stdout}`);
        assert.match(r.stdout, /Unknown model/);
        assert.doesNotMatch(r.stdout, /https:/);
    }
});

// A stand-in for wget and curl: records each URL, then serves wrong bytes,
// or fails as an HTTP error (wget exit 8, curl exit 22) for a host listed
// in FAKE_HTTP_ERROR.
function stubDir() {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-dl-'));
    const bin = path.join(dir, 'bin');
    fs.mkdirSync(bin);
    const stub = `#!/bin/bash
out=""; url=""; prev=""
for a in "$@"; do
  if [[ "$prev" == "-O" || "$prev" == "-o" ]]; then out="$a"; fi
  case "$a" in https://*) url="$a" ;; esac
  prev="$a"
done
echo "$url" >> "$FAKE_LOG"
host="\${url#https://}"; host="\${host%%/*}"
if [[ -n "\${FAKE_HTTP_ERROR:-}" && "$host" == "$FAKE_HTTP_ERROR" ]]; then
  [[ "$(basename "$0")" == wget ]] && exit 8 || exit 22
fi
printf 'not the model' > "$out"
`;
    for (const name of ['wget', 'curl']) fs.writeFileSync(path.join(bin, name), stub, { mode: 0o755 });
    return { dir, bin, log: path.join(dir, 'calls.log'), models: path.join(dir, 'models') };
}

test('a file that does not match the pinned SHA-256 is refused, and the next site is tried', () => {
    const s = stubDir();
    const r = run(['--model', 'qwen3-0.6b', '--dir', s.models], { PATH: `${s.bin}:${process.env.PATH}`, FAKE_LOG: s.log });
    assert.notStrictEqual(r.status, 0, r.stdout);
    assert.match(r.stdout, /SHA-256 does not match/);
    // One attempt per site: retrying a site that served other content would get it again.
    assert.deepStrictEqual(fs.readFileSync(s.log, 'utf8').trim().split('\n'), [HF, MS]);
    assert.deepStrictEqual(fs.existsSync(s.models) ? fs.readdirSync(s.models) : [], [], 'no model and no .part file is left');
});

test('an HTTP error moves to the next site at once, without the retries', () => {
    const s = stubDir();
    const started = Date.now();
    const r = run(['--model', 'qwen3-0.6b', '--dir', s.models],
        { PATH: `${s.bin}:${process.env.PATH}`, FAKE_LOG: s.log, FAKE_HTTP_ERROR: 'huggingface.co' });
    assert.notStrictEqual(r.status, 0);
    assert.ok(Date.now() - started < 8000, 'no back-off wait after an HTTP error');
    assert.deepStrictEqual(fs.readFileSync(s.log, 'utf8').trim().split('\n'), [HF, MS]);
    assert.match(r.stdout, /Hugging Face \(United States\)/);
    assert.match(r.stdout, /ModelScope \(China\)/);
});

test('a file already there that does not match is moved aside, never deleted', () => {
    const s = stubDir();
    fs.mkdirSync(s.models);
    const existing = path.join(s.models, 'Qwen3-0.6B-Q4_K_M.gguf');
    fs.writeFileSync(existing, 'an older file');
    const r = run(['--model', 'qwen3-0.6b', '--dir', s.models], { PATH: `${s.bin}:${process.env.PATH}`, FAKE_LOG: s.log });
    assert.notStrictEqual(r.status, 0);
    const aside = fs.readdirSync(s.models).filter((f) => f.startsWith('Qwen3-0.6B-Q4_K_M.gguf.mismatch-'));
    assert.strictEqual(aside.length, 1, fs.readdirSync(s.models).join(','));
    assert.strictEqual(fs.readFileSync(path.join(s.models, aside[0]), 'utf8'), 'an older file');
    assert.ok(!fs.existsSync(existing));
});

test('with no SHA-256 tool the script stops before downloading anything', () => {
    const s = stubDir();
    // Every command of the system except the checksum tools.
    const sys = path.join(s.dir, 'sys');
    fs.mkdirSync(sys);
    for (const d of ['/usr/bin', '/bin']) {
        if (!fs.existsSync(d)) continue;
        for (const f of fs.readdirSync(d)) {
            if (['sha256sum', 'shasum', 'wget', 'curl'].includes(f) || fs.existsSync(path.join(sys, f))) continue;
            fs.symlinkSync(path.join(d, f), path.join(sys, f));
        }
    }
    const r = run(['--model', 'qwen3-0.6b', '--dir', s.models], { PATH: `${s.bin}:${sys}`, FAKE_LOG: s.log });
    assert.notStrictEqual(r.status, 0);
    assert.match(r.stdout + r.stderr, /sha256sum/);
    assert.ok(!fs.existsSync(s.log), 'nothing was downloaded');
});
