// =============================================================================
// FILE: launcher/saved-check.js
// PURPOSE:
//   What the main process accepts from the page for things that the NODE saves
//   (main/node-chats.js, main/node-presets.js). The NODE checks their lengths.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const ID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

/** An ID that the page made for a chat or for instructions. */
const isId = (id) => typeof id === 'string' && ID.test(id);

/** Instructions: { name, text }. */
const isInstructions = (i) => i !== null && typeof i === 'object' && typeof i.name === 'string' && typeof i.text === 'string';

module.exports = { isId, isInstructions };
