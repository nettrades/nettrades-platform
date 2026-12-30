// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/sign-in-again.js
// PURPOSE:
//   Sends a request of a page, and when the Coordinator wants a recent sign-in
//   for it (#571), asks the person to confirm that it's them and sends it once
//   more:
//
//     const r = await SignInAgain.send(() => fetch(...));
//
//   They sign in in a window of its own (/auth/again), so the page below keeps
//   what was typed. That window says on a BroadcastChannel, which only pages of
//   this very site can use, that it is done (signed-in-again.js).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global ConfirmPerson */
/* exported SignInAgain */
'use strict';

const SignInAgain = (() => {
    let channel = null;
    const stop = () => { channel?.close(); channel = null; };

    const begin = () => new Promise((resolve) => {
        stop();
        channel = new BroadcastChannel('nettrades-sign-in');
        channel.onmessage = () => { stop(); resolve({ ok: true }); };
        if (!window.open('/auth/again', 'nettrades-sign-in', 'popup,width=520,height=760')) {
            stop();
            resolve({ ok: false, error: 'your browser did not open the page. Allow this site to open windows, then try again' });
        }
    });

    const wanted = (r) => ConfirmPerson.needed(r.status, r.headers.get('WWW-Authenticate'));

    async function send(request) {
        const r = await request();
        return wanted(r) && await ConfirmPerson.ask({ begin, cancel: stop }) ? request() : r;
    }
    return { send, wanted };
})();
