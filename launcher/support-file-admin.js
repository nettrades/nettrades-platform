// =============================================================================
// FILE: launcher/support-file-admin.js
// PURPOSE:
//   The support file on the page Diagnosis (#893, src/core/support_files.py):
//   one file with what somebody needs to help with this installation. For the
//   Launcher's Organisation and the Coordinator's admin console:
//     SupportFile.part({ call, failure })   failure: as in diagnosis-admin.js
//
//   An administrator has the server make it, reads all of it here, and only
//   then saves it on their own computer. NETTRADES sends it nowhere. Which
//   things may be in it is decided on the server (scripts/support-file.py), so
//   this page shows the text as it is and takes nothing out.
//
//   The server comes within a minute and needs some minutes. Until then the
//   page looks again by itself. diagnosis-admin.js shows this part below its
//   results, and only to those who may use it. The image of the web pages
//   holds a copy of this file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const LOOK_AGAIN = 5000; // ms, while the server makes it
    // A page that nobody uses stops asking, so the person is signed out in time.
    const LOOK_FOR = 20 * 60 * 1000;
    const COMMAND = './scripts/nettrades support-file';

    /** What became of the last order, when there is no file: a sentence or ''. */
    function inVain({ waiting, failed, late }) {
        if (waiting) return '';
        if (failed) return `The server couldn't make it. Try again, or run this on the server: ${COMMAND}`;
        return late ? `The server hasn't brought it. Run this on the server: ${COMMAND}` : '';
    }

    /** The name of the saved file. Nothing of the installation is in it. */
    const nameOf = (at) => `nettrades-support-${at.slice(0, 16).replace(/:/g, '-')}.txt`;

    function part({ call, failure }) {
        let waiting = null; // the timer, while the server makes it
        let until = 0; // when the waiting ends
        const logs = h('input', { type: 'checkbox' });
        const inside = h('div', {});
        const status = h('p', { class: 'connections-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);
        const date = (at) => new Date(at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });

        function save({ text, at }) {
            const url = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
            h('a', { href: url, download: nameOf(at) }).click();
            setTimeout(() => URL.revokeObjectURL(url), 60000); // the download has begun by then
        }

        const order = (text, look) => [
            h('label', {}, logs, ' Also the faults in the logs of the last 24 hours, without their messages'),
            h('div', { class: 'connections-buttons' }, button(text, () => change('POST', { logs: logs.checked }), look)),
        ];

        function show(has) {
            if (has.waiting) return inside.replaceChildren(h('p', {}, '⏳ The server comes for it within a minute, and then needs some minutes. You can leave this page.'));
            if (!has.file) {
                const why = inVain(has);
                return inside.replaceChildren(...[why && h('p', { class: 'failed' }, why), ...order('Make the file', 'primary')].filter(Boolean));
            }
            const { text, by, at, until: end } = has.file;
            return inside.replaceChildren(
                h('p', {}, `Ordered by ${by}, made ${date(at)}. It is deleted here ${date(end)}. This is all that is in it:`),
                h('pre', { tabindex: '0', 'aria-label': 'The support file' }, text),
                h('div', { class: 'connections-buttons' }, button('Save it on this computer', () => save(has.file), 'primary'), button('Delete it', () => change('DELETE'))),
                h('details', {}, h('summary', {}, 'Make a new one'), h('p', { class: 'connections-hint' }, 'It takes the place of this one.'), ...order('Make a new file')));
        }

        function lookAgain() {
            clearTimeout(waiting);
            if (Date.now() < until) waiting = setTimeout(() => { if (box.offsetParent) load(); }, LOOK_AGAIN);
        }
        function take(data) {
            clearTimeout(waiting);
            show(data);
            if (data.waiting) lookAgain();
        }

        async function load() {
            const r = await call('GET', '/diagnosis/support-file');
            // An older Coordinator has none.
            box.hidden = r.status === 404;
            if (r.ok) return take(r.data);
            if (r.status >= 500 || !r.status) lookAgain(); // it may only be starting
            return inside.replaceChildren(h('p', { class: 'failed' }, failure(r)));
        }

        async function change(method, body) {
            until = Date.now() + LOOK_FOR;
            const r = await call(method, '/diagnosis/support-file', body);
            say(r.ok ? '' : `Not done: ${failure(r)}`, !r.ok);
            if (r.ok) take(r.data);
        }

        const box = h('section', { class: 'support-file', hidden: true },
            h('h4', {}, 'A file for somebody who helps'),
            h('p', { class: 'connections-hint' }, 'Versions, how each service is, and the results of the checks. No names, addresses, passwords, settings or conversations. NETTRADES sends it nowhere: you read it first, and you decide who gets it.'),
            inside, status);
        /** may: whether this person can use it. */
        box.refresh = async (may) => {
            until = Date.now() + LOOK_FOR;
            if (!may) {
                clearTimeout(waiting);
                box.hidden = true;
                return;
            }
            say('');
            await load();
        };
        return box;
    }

    const api = { inVain, nameOf, part };
    root.SupportFile = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
