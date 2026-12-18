// =============================================================================
// FILE: launcher/test/page-source.js
// PURPOSE:
//   The Launcher page is index.html (markup) plus page.js (its script, moved
//   out of an inline <script> block for issue #195). Tests that check what
//   the page renders or calls read both, through pageSource(), so a check
//   covers the code wherever it lives.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const fs = require('node:fs');
const path = require('node:path');

const PAGE_FILES = ['index.html', 'page.js'];

function pageSource() {
    return PAGE_FILES.map((f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8')).join('\n');
}

module.exports = { pageSource, PAGE_FILES };
