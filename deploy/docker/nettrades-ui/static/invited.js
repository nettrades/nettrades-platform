// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/invited.js
// PURPOSE:
//   The page of a personal invitation link, /auth/invited#nti_... (#638). The
//   secret stays behind the # until the person presses the button: a program
//   that only looks at links, as mail and chat programs do, uses nothing up.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

(() => {
    const go = document.getElementById('invited-go');
    if (!go) return; // another page around signing in
    const link = location.hash.slice(1);
    const status = document.getElementById('invited-status');
    // Not in the history of this browser either.
    history.replaceState(null, '', location.pathname);
    if (!/^nti_[A-Za-z0-9_-]{43}$/.test(link)) {
        status.textContent = 'This link is not complete. Copy all of it, or ask for a new one.';
        return;
    }
    go.hidden = false;
    go.addEventListener('click', async () => {
        go.disabled = true;
        status.textContent = '';
        try {
            const r = await fetch('/auth/invited', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ link }) });
            if (!r.ok) throw new Error();
            location.assign((await r.json()).address);
        } catch {
            status.textContent = 'That did not work. Try again in a moment.';
            go.disabled = false;
        }
    });
})();
