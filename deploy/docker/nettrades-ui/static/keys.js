// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/keys.js
// PURPOSE:
//   The page /keys (templates/keys.html): the panel of the API keys
//   (keys-admin.js), with those of the person who is signed in, and their own
//   access to business systems (connections-admin.js) with the changes that
//   were proposed to them there (my-changes.js).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global ConnectionsAdmin, KeysAdmin, MyChanges, SignInAgain */
'use strict';

/** One request to the Coordinator, which the app passes on (app/keys.py). */
async function call(method, path, body) {
    let r;
    try {
        r = await SignInAgain.send(() => fetch(`/ui/keys${path}`, {
            method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body),
        }));
    } catch {
        return { ok: false, error: "This page can't be reached. Is this computer still connected?" };
    }
    if (r.status === 401 && !SignInAgain.wanted(r)) location.href = '/auth/login?next=/keys';
    return { ok: r.ok, status: r.status, data: await r.json().catch(() => null) };
}

for (const panel of [KeysAdmin.mine({ call }), ConnectionsAdmin.mine({ call }), MyChanges.panel({ call })]) {
    document.getElementById('page').append(panel);
    panel.refresh();
}
