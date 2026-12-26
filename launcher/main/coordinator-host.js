// =============================================================================
// FILE: launcher/main/coordinator-host.js
// PURPOSE:
//   A Coordinator on this computer: where its files and its models are, and
//   its .env. Only what installs, runs or administers a Coordinator uses this
//   file; the parts for the NODE must not (test/node-path.test.js).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const path = require('path');
const fs = require('fs');
const os = require('os');
const { app } = require('electron');
const { readConfig } = require('./config');

// The checkout that the Launcher runs from. An installed Launcher has its
// resources instead: the list of modules, and no scripts.
const isPackaged = app.isPackaged;

const PROJECT_ROOT = isPackaged ? process.resourcesPath : path.join(__dirname, '..', '..');

// Models directory (where llama.cpp and Dynamo look for models).
// Resolution order:
//   1. NETTRADES_MODELS_DIR env var
//   2. models_dir in ~/.config/nettrades-launcher/config.json
//   3. ~/nettrades-platform/deploy/docker/dynamo-data/models
// The packaged AppImage runs from a mount point that does not contain
// the git repo, so the env var / config / homedir defaults are used
// instead of PROJECT_ROOT.
function resolveModelsDir() {
    if (process.env.NETTRADES_MODELS_DIR) return process.env.NETTRADES_MODELS_DIR;
    try {
        const { models_dir: chosen } = readConfig();
        if (chosen) return chosen;
    } catch { /* the usual folder */ }
    return path.join(os.homedir(), 'nettrades-platform', 'deploy', 'docker', 'dynamo-data', 'models');
}

const MODELS_DIR = resolveModelsDir();

// .env file path
const ENV_FILE = path.join(PROJECT_ROOT, 'deploy', 'docker', '.env');

function readEnvFile() {
    try {
        if (!fs.existsSync(ENV_FILE)) return {};
        const content = fs.readFileSync(ENV_FILE, 'utf8');
        const out = {};
        for (const line of content.split('\n')) {
            const m = line.match(/^([A-Z_][A-Z0-9_]*)=(.*)$/);
            if (!m) continue;
            let v = m[2].trim();
            if ((v.startsWith('"') && v.endsWith('"')) ||
                (v.startsWith("'") && v.endsWith("'"))) {
                v = v.slice(1, -1);
            }
            out[m[1]] = v;
        }
        return out;
    } catch {
        return {};
    }
}

module.exports = { isPackaged, PROJECT_ROOT, readEnvFile, MODELS_DIR, ENV_FILE };
