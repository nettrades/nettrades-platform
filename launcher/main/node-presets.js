// =============================================================================
// FILE: launcher/main/node-presets.js
// PURPOSE:
//   The instructions that a person saved for the models on this computer
//   (#296): listing, saving and deleting them. What the page sends is checked
//   here, and again by the NODE, which keeps them. They are never logged.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { registerSafe } = require('./context');
const { nodeCall } = require('./node');
const { isId, isInstructions } = require('../saved-check');

const refused = { success: false, error: 'invalid instructions' };

registerSafe('node-presets', async () => nodeCall((c) => c.presets()));

registerSafe('node-preset-save', async (_, id, what) => (isId(id) && isInstructions(what)
    ? nodeCall((c) => c.presetPut(id, { name: what.name, text: what.text })) : refused));

registerSafe('node-preset-delete', async (_, id) => (isId(id) ? nodeCall((c) => c.presetDelete(id)) : refused));
