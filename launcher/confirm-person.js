// =============================================================================
// FILE: launcher/confirm-person.js
// PURPOSE:
//   Asks a person to confirm that it's them, before a step that needs a recent
//   sign-in (#571), in the Launcher and on the web pages. The Coordinator says
//   when that is so: 401 with "insufficient_user_authentication" (RFC 9470).
//
//     ConfirmPerson.ask({ begin, cancel })    a promise: true when they did
//
//   begin() opens the page to sign in, and gives { ok } or { ok: false, error }
//   when that is over; it can be called again while it waits. cancel() ends the
//   wait. The page below stays as it is, so whoever asked sends the same
//   request again and nothing is typed twice. Requests that come at the same
//   time share one question.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

const ConfirmPerson = (() => {
    /** Whether an answer asks for it: its status and its WWW-Authenticate. */
    const needed = (status, challenge) => status === 401 && /error="insufficient_user_authentication"/.test(challenge || '');

    function open({ begin, cancel = () => {} }, done) {
        let answer = false;
        let turn = 0; // only what the last press began counts
        const status = h('p', { class: 'confirm-person-status', role: 'status' });
        const go = h('button', { type: 'button', class: 'btn btn-primary', autofocus: '', click: press }, 'Sign in again');
        const dialog = h('dialog', { class: 'confirm-person', 'aria-labelledby': 'confirm-person-title', close: () => { turn += 1; dialog.remove(); if (!answer) cancel(); done(answer); } },
            h('h2', { id: 'confirm-person-title' }, 'Confirm that it’s you'),
            h('p', {}, 'This step needs a recent sign-in. Sign in again on the page that opens. After that it goes on from here, and nothing that you typed is lost.'),
            status,
            h('div', { class: 'buttons' }, go, h('button', { type: 'button', class: 'btn', click: () => dialog.close() }, 'Cancel')));

        async function press() {
            const mine = ++turn;
            status.classList.remove('failed');
            status.textContent = 'Waiting for you on the page that opened…';
            go.textContent = 'Open the page again';
            const r = await begin();
            if (mine !== turn) return;
            if (r.ok) { answer = true; dialog.close(); return; }
            status.classList.add('failed');
            status.textContent = `Not confirmed: ${r.error}`;
            go.textContent = 'Try again';
        }
        document.body.append(dialog);
        dialog.showModal();
    }

    let asking = null;
    function ask(how) {
        asking ||= new Promise((resolve) => { open(how, resolve); }).finally(() => { asking = null; });
        return asking;
    }

    return { ask, needed };
})();

if (typeof module !== 'undefined') module.exports = ConfirmPerson;
