// =============================================================================
// FILE: launcher/main/config.js
// PURPOSE:
//   What the Launcher remembers: config.json in its own folder. A file that
//   can't be read is an error for the caller, who knows the safe answer.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { app } = require('electron');

const file = () => path.join(app.getPath('userData'), 'config.json');

/** Everything that is remembered; {} at first. Throws when it can't be read. */
function readConfig() {
    return fs.existsSync(file()) ? JSON.parse(fs.readFileSync(file(), 'utf8')) : {};
}

/** Changes some values and keeps the rest. Whole, or not at all. */
function changeConfig(changes) {
    const next = { ...readConfig(), ...changes };
    fs.writeFileSync(`${file()}.new`, JSON.stringify(next, null, 2));
    fs.renameSync(`${file()}.new`, file());
    return next;
}

module.exports = { readConfig, changeConfig };
