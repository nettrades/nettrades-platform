// =============================================================================
// FILE: launcher/main/join-tokens.js
// PURPOSE:
//   Tokens with which another computer joins the Coordinator (#337,
//   enrolment-tokens.js).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const path = require('path');
const fs = require('fs');
const { app, dialog } = require('electron');
const enrolmentTokens = require('../enrolment-tokens');
const { getWindow, registerSafe, logInfo } = require('./context');
const { getLangGraphUrl, getLangGraphApiKey } = require('./coordinator');

// Tokens tab: Coordinator enrolment tokens (#337, enrolment-tokens.js)
// A NODE, such as a GPU worker, joins this Coordinator with a single-use
// enrolment token. Every call is made here with the service key; the page
// gets only the Coordinator's answer, never the key. A new token is shown
// once on the page and kept in tokenVault (memory only, a few minutes) so
// "Save to file" can write it: the page asks for it by id, so the token is
// never an IPC argument. Log lines name a token by its id, never its value.
const tokenVault = new enrolmentTokens.TokenVault();

function enrolmentTokenDeps() {
    return {
        fetch,
        baseUrl: getLangGraphUrl(),
        apiKey: getLangGraphApiKey(),
        vault: tokenVault,
        fs,
        logf: logInfo,
    };
}

// The open tokens, or with { includeClosed: true } every one.
registerSafe('list-tokens', async (_evt, opts) => {
    return enrolmentTokens.listTokens(enrolmentTokenDeps(), {
        includeClosed: Boolean(opts && opts.includeClosed),
    });
});

// { role, ttlSeconds }: checked against the tab's choices before any call.
registerSafe('create-token', async (_evt, opts) => {
    return enrolmentTokens.createToken(enrolmentTokenDeps(), opts || {});
});

registerSafe('revoke-token', async (_evt, tokenId) => {
    return enrolmentTokens.revokeToken(enrolmentTokenDeps(), tokenId);
});

// Writes a token made in this session to a new file (mode 0600) that the
// administrator chooses here, in the main process. Only the id comes from
// the page.
registerSafe('save-enrolment-token', async (_evt, tokenId) => {
    const id = enrolmentTokens.validId(tokenId);
    if (id === null) return { success: false, error: 'Unknown token.' };
    if (tokenVault.get(id) === null) {
        return enrolmentTokens.saveTokenFile(enrolmentTokenDeps(), id, '');
    }
    const choice = await dialog.showSaveDialog(getWindow(), {
        title: 'Save the enrolment token',
        defaultPath: path.join(app.getPath('home'), `nettrades-join-token-${id}.txt`),
        buttonLabel: 'Save',
        // An existing file is never overwritten (saveTokenFile refuses it),
        // so there is no overwrite question to ask.
        properties: ['createDirectory'],
    });
    if (choice.canceled || !choice.filePath) return { success: false, canceled: true };
    return enrolmentTokens.saveTokenFile(enrolmentTokenDeps(), id, choice.filePath);
});

// The page closed the token's window: forget the token at once.
registerSafe('forget-enrolment-token', async (_evt, tokenId) => {
    const id = enrolmentTokens.validId(tokenId);
    if (id !== null) tokenVault.forget(id);
    return { success: true };
});
