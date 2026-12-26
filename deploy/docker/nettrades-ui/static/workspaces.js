// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/workspaces.js
// PURPOSE:
//   The page /workspaces (templates/workspaces.html): the panel of the
//   workspaces (workspaces-admin.js) for somebody who manages some of them.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global WorkspacesAdmin */
'use strict';

/** One request to the Coordinator, which the app passes on (app/workspaces.py). */
async function call(method, path, body) {
    let r;
    try {
        r = await fetch(`/ui/workspaces${path}`, {
            method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body),
        });
    } catch {
        return { ok: false, error: "This page can't be reached. Is this computer still connected?" };
    }
    if (r.status === 401) location.href = '/auth/login?next=/workspaces';
    return { ok: r.ok, status: r.status, data: await r.json().catch(() => null) };
}

const panel = WorkspacesAdmin.panel({ call });
document.getElementById('page').append(panel);
panel.refresh();
