// =============================================================================
// FILE: launcher/main/docker-models.js
// PURPOSE:
//   The model files of the Coordinator's own engines on this computer.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const path = require('path');
const fs = require('fs');
const { dialog } = require('electron');
const { spawn } = require('child_process');
const { getWindow, registerSafe, logError, logSuccess } = require('./context');
const { PROJECT_ROOT, MODELS_DIR } = require('./coordinator-host');

let downloadProcess = null;

/** Whether the page can offer a model for the Coordinator's own engines. */
const canDownloadForStack = () => process.platform !== 'win32' && fs.existsSync(path.join(PROJECT_ROOT, 'scripts', 'download-model.sh'));

// Model Management

registerSafe('list-models', () => ({ success: true, canDownload: canDownloadForStack(), models: listModels() }));

registerSafe('download-model', async (event, options) => {
    const { model = 'deepseek-1.5b', format = 'gguf' } = options || {};

    // SECURITY: validate renderer input before spawning. The previous
    // version used `bash -c` with interpolated model/format, which both
    // allows shell injection and breaks on Windows usernames with spaces.
    const MODEL_RE = /^[A-Za-z0-9._:-]+$/;
    const FORMAT_RE = /^(gguf|hf|safetensors)$/;
    if (!MODEL_RE.test(model)) {
        return { success: false, error: `Invalid model name: ${model}` };
    }
    if (!FORMAT_RE.test(format)) {
        return { success: false, error: `Invalid format: ${format}` };
    }

    const scriptPath = path.join(PROJECT_ROOT, 'scripts', 'download-model.sh');
    if (!fs.existsSync(scriptPath)) {
        return { success: false, error: `Download script not found: ${scriptPath}` };
    }
    if (!fs.existsSync(MODELS_DIR)) {
        fs.mkdirSync(MODELS_DIR, { recursive: true });
    }

    return new Promise((resolve) => {
        // spawn(program, argsArray) — no shell, no quoting, no injection.
        downloadProcess = spawn('bash', [
            scriptPath,
            '--model', model,
            '--format', format,
            '--dir', MODELS_DIR,
        ], {
            cwd: PROJECT_ROOT,
            env: { ...process.env },
            shell: false,
        });

        let output = '';
        downloadProcess.stdout.on('data', (data) => { output += data.toString(); });
        downloadProcess.stderr.on('data', (data) => { output += data.toString(); });
        downloadProcess.on('close', (code) => {
            downloadProcess = null;
            if (code === 0) {
                logSuccess(`Model ${model} downloaded successfully`);
                resolve({ success: true, output });
            } else {
                logError(`Model download failed with code ${code}`);
                resolve({ success: false, error: output || `Process exited with code ${code}` });
            }
        });
    });
});

// Models are added with 'upload-model' (below), which opens the file picker
// in the main process. There is no handler that copies a path sent by the
// page.

function listModels() {
    const models = [];
    if (!fs.existsSync(MODELS_DIR)) return models;

    try {
        const files = fs.readdirSync(MODELS_DIR);
        for (const file of files) {
            const fullPath = path.join(MODELS_DIR, file);
            const stats = fs.statSync(fullPath);

            if (stats.isDirectory()) {
                // Check for config.json (HF model)
                if (fs.existsSync(path.join(fullPath, 'config.json'))) {
                    models.push({
                        name: file,
                        type: 'hf',
                        path: fullPath,
                        size: getDirectorySize(fullPath),
                        format: 'Hugging Face',
                    });
                }
            } else if (file.endsWith('.gguf')) {
                models.push({
                    name: file.replace('.gguf', ''),
                    type: 'gguf',
                    path: fullPath,
                    size: stats.size,
                    format: 'GGUF (llama.cpp)',
                });
            }
        }
    } catch (error) {
        logError(`Error listing models: ${error.message}`);
    }
    return models;
}

function getDirectorySize(dirPath) {
    let size = 0;
    try {
        const files = fs.readdirSync(dirPath);
        for (const file of files) {
            const fullPath = path.join(dirPath, file);
            const stats = fs.statSync(fullPath);
            if (stats.isDirectory()) {
                size += getDirectorySize(fullPath);
            } else {
                size += stats.size;
            }
        }
    } catch {}
    return size;
}

// MODEL UPLOAD (NEW 2026-10-22)
// Opens a native file dialog, then copies the selected file into MODELS_DIR.
// Supports .gguf (llama.cpp), .safetensors (HF single file), and directories
// containing config.json (HF model). For directories, the user must select
// any file inside and we copy the whole directory.

registerSafe('upload-model', async () => {
    const result = await dialog.showOpenDialog(getWindow(), {
        title: 'Select a model file or a HuggingFace model directory',
        properties: ['openFile', 'openDirectory'],
        filters: [
            { name: 'GGUF / Safetensors', extensions: ['gguf', 'safetensors', 'bin'] },
            { name: 'HuggingFace config', extensions: ['json'] },
            { name: 'All files', extensions: ['*'] },
        ],
    });

    if (result.canceled || !result.filePaths || result.filePaths.length === 0) {
        return { success: false, canceled: true };
    }

    const srcPath = result.filePaths[0];
    const stat = fs.statSync(srcPath);
    let destPath;

    try {
        if (!fs.existsSync(MODELS_DIR)) {
            fs.mkdirSync(MODELS_DIR, { recursive: true });
        }

        if (stat.isDirectory()) {
            // HuggingFace model directory — copy the whole directory.
            const dirname = path.basename(srcPath);
            destPath = path.join(MODELS_DIR, dirname);
            if (fs.existsSync(destPath)) {
                return {
                    success: false,
                    error: `A model named "${dirname}" already exists in ${MODELS_DIR}. Delete it first.`,
                };
            }
            // Recursive copy
            fs.cpSync(srcPath, destPath, { recursive: true });
        } else {
            // Single file (GGUF, safetensors, bin).
            const filename = path.basename(srcPath);
            destPath = path.join(MODELS_DIR, filename);
            if (fs.existsSync(destPath)) {
                return {
                    success: false,
                    error: `A model named "${filename}" already exists in ${MODELS_DIR}. Delete it first.`,
                };
            }
            fs.copyFileSync(srcPath, destPath);
        }

        logSuccess(`Model uploaded: ${destPath}`);
        return { success: true, path: destPath };
    } catch (error) {
        logError(`Model upload failed: ${error.message}`);
        return { success: false, error: error.message };
    }
});

