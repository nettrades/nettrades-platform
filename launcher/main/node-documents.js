// =============================================================================
// FILE: launcher/main/node-documents.js
// PURPOSE:
//   The documents that the person adds for the assistant on this computer
//   (#647). The NODE keeps their text and has the rules. The page never names a
//   file: it comes from the window of the operating system.
//   A file that goes with one question (#296) is another matter: the person
//   gives it to the page, and the NODE only says what is in it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const { dialog } = require('electron');
const { registerSafe, getWindow } = require('./context');
const { nodeCall, withNodeError } = require('./node');
const downloadSites = require('../download-sites');
const { textOf } = require('../document-text');

const call = async (f) => withNodeError(await nodeCall(f));
const isId = (v) => typeof v === 'string' && /^[0-9a-f]{32}$/.test(v);

registerSafe('node-documents', () => call((c) => c.documents()));

/** Adds each file that the person chose; those that couldn't be are in failed. */
registerSafe('node-documents-add', async () => {
    const before = await call((c) => c.documents());
    if (!before.success) return before;
    const { available, why, kinds, limits } = before.data;
    if (!available) return { success: false, error: why };
    const { canceled, filePaths } = await dialog.showOpenDialog(getWindow(), {
        title: 'Documents that a model on this computer may search', buttonLabel: 'Add',
        filters: [{ name: 'Documents', extensions: kinds.map((k) => k.slice(1)) }], properties: ['openFile', 'multiSelections'],
    });
    if (canceled || !filePaths.length) return { ...before, cancelled: true };
    const failed = [];
    for (const file of filePaths) {
        const name = path.basename(file);
        try {
            const { size } = await fs.stat(file);
            if (size > limits.file_bytes) throw new Error(`it is larger than ${Math.floor(limits.file_bytes / 2 ** 20)} MB`);
            const content = await fs.readFile(file);
            const r = await call((c) => c.documentAdd(name, content));
            if (!r.success) throw new Error(r.error);
        } catch (e) {
            failed.push({ name, why: e.message });
        }
    }
    return { ...await call((c) => c.documents()), added: filePaths.length - failed.length, failed };
});

/** The text of a file, for a question to a model on this computer: { success, text }. */
registerSafe('node-file-text', async (_, name, bytes) => {
    if (typeof name !== 'string' || !name || !(bytes instanceof Uint8Array || bytes instanceof ArrayBuffer)) return { success: false, error: 'this is not a file' };
    const r = await call((c) => c.documentRead(name.slice(-255), Buffer.from(bytes)));
    if (!r.success) return { success: false, status: r.status, error: r.error };
    return { success: true, text: textOf(r.data.parts, /\.(pptx|odp)$/i.test(name) ? 'Slide' : /\.pdf$/i.test(name) ? 'Page' : '') };
});

// The model that finds them by meaning too: from which site is the person's choice, the file is the NODE's.
registerSafe('node-meaning-get', (_, site) => (downloadSites.validSite(site) ? call((c) => c.meaningGet(site)) : { success: false, error: 'invalid site' }));
registerSafe('node-meaning-remove', () => call((c) => c.meaningRemove()));

registerSafe('node-document-remove', (_, id) => (isId(id) ? call((c) => c.documentRemove(id)) : { success: false, error: 'invalid document' }));

registerSafe('node-document-passage', (_, id, number) => (isId(id) && Number.isInteger(number) && number > 0
    ? call((c) => c.documentPassage(id, number)) : { success: false, error: 'invalid passage' }));
