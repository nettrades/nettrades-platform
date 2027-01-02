// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/workflows.js
// PURPOSE:
//   The page /workflows (templates/workflows.html): the panel of
//   workflows-admin.js, for the person who is signed in. The admin console loads
//   this file too, and asks with the same function.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global SignInAgain, WorkflowEditor, WorkflowsAdmin */
/* exported askForWorkflows */
'use strict';

/** One request to the Coordinator, which the app passes on (app/workflows.py). */
async function askForWorkflows(method, path, body, workspace) {
    let r;
    try {
        r = await SignInAgain.send(() => fetch(`/ui/workflows${path}`, {
            method, headers: { 'Content-Type': 'application/json', ...(workspace && { 'X-NETTRADES-Workspace': workspace }) },
            body: body === undefined ? undefined : JSON.stringify(body),
        }));
    } catch {
        return { ok: false, error: "This page can't be reached. Is this computer still connected?" };
    }
    // What somebody is building stays on the page: they sign in, in another tab,
    // and save then. A page without changes goes to the sign-in itself.
    if (r.status === 401 && !SignInAgain.wanted(r) && !WorkflowEditor.unsaved()) location.href = `/auth/login?next=${encodeURIComponent(location.pathname)}`;
    return { ok: r.ok, status: r.status, data: await r.json().catch(() => null) };
}

// Closing the window with changes that aren't saved: the browser asks first.
window.addEventListener('beforeunload', (e) => { if (WorkflowEditor.unsaved()) e.preventDefault(); });

const workflowsPage = document.getElementById('workflows-page');
if (workflowsPage) {
    const panel = WorkflowsAdmin.panel({ call: askForWorkflows });
    workflowsPage.append(panel);
    panel.refresh();
}
