// =============================================================================
// FILE: launcher/document-text.js
// PURPOSE:
//   The text of a document as a model is sent it, from the pieces that a
//   reader gives: the NODE on this computer (#296) or the Coordinator's
//   document reader (#620). The pages and headings stay in it, so that an
//   answer can say where something is.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

/** parts: [{ page, heading, text }]. where: what a page is called, or '' when its number says nothing to a person. */
const textOf = (parts, where) => parts.map((p) => {
    const above = [where && p.page ? `${where} ${p.page}` : '', p.heading].filter(Boolean).join(': ');
    return above ? `[${above}]\n${p.text}` : p.text;
}).join('\n\n');

module.exports = { textOf };
