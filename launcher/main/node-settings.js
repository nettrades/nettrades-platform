// =============================================================================
// FILE: launcher/main/node-settings.js
// PURPOSE:
//   Settings of the NODE on this computer: its keys for other programs, its
//   policy, its private network, and whether it can be sold.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const policyView = require('../policy-view');
const appKeys = require('../app-keys');
const { registerSafe } = require('./context');
const { nodeCall } = require('./node');

// WireGuard through the daemon (501 = not managed on this OS).
registerSafe('node-wireguard-status', async () => nodeCall((c) => c.wireguardStatus()));

registerSafe('node-wireguard-action', async (_, action) => {
    if (!['start', 'stop', 'uninstall'].includes(action)) return { success: false, error: 'invalid action' };
    return nodeCall((c) => c.wireguardAction(action));
});

// Application keys for the NODE's local API (#178). Requests are checked by
// app-keys.js, then by the daemon. The created key is in the daemon's answer
// once and goes straight to the page: these handlers log nothing.
registerSafe('node-keys-list', async () => nodeCall((c) => c.keysList()));

registerSafe('node-key-create', async (_, req) => {
    const r = appKeys.createBody(req);
    if (!r.ok) return { success: false, error: r.error };
    return nodeCall((c) => c.keyCreate(r.body));
});

// The NODE's operational mode and API formats (#184). The body is checked
// here too, so the renderer can't send anything but the API formats: the
// mode is changed below, where a looser one is asked about first.
registerSafe('node-policy-get', async () => nodeCall((c) => c.policyGet()));

registerSafe('node-policy-set', async (_, body) => {
    if (!policyView.validBody(body) || 'operational_mode' in body) return { success: false, error: 'invalid settings' };
    return nodeCall((c) => c.policySet(body));
});

registerSafe('node-key-revoke', async (_, id) => {
    if (!appKeys.validId(id)) return { success: false, error: 'invalid key id' };
    return nodeCall((c) => c.keyRevoke(id));
});

// Whether this computer can be sold, and why not (#218). Read only, no
// arguments from the page; selling-view.js decides what the panel shows.
registerSafe('node-selling-eligibility', async () => nodeCall((c) => c.sellingEligibility()));
