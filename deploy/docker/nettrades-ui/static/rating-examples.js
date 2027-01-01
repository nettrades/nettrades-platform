// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/rating-examples.js
// PURPOSE:
//   Rated answers that administrators may read (#609), both sides of it:
//
//     RatingExamples.tick(message, send)   // in the chat, under 👍 and 👎
//     RatingExamples.panel({ call })       // in the admin console: the file
//
//   The tick is never set beforehand, and counts for one answer. It is offered
//   only where the Coordinator keeps the conversation, because the texts are
//   read from there, and only if the organisation wants it.
//
//   The file has a line of JSON for each answer, as scripts/evals/feedback.py
//   takes it. It is put together here, so a page that fails leaves no half file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, Experts */

(function (root) {
    'use strict';

    const MOST = 5000; // answers in one file; the browser holds all of them
    const DAYS = 90;

    // Whether the organisation wants examples. Asked once, when the first
    // rating is there; after an error the next rating asks again.
    let wanted = null;
    function offered() {
        wanted ??= Experts.call('GET', '/ratings/session').then((c) => c.examples === true, () => { wanted = null; return false; });
        return wanted;
    }

    /** The tick for one rated answer. send(yes) saves it, and throws when that fails. */
    function tick(message, send) {
        const line = h('label', { class: 'rating-example' });
        const said = h('span', { role: 'status' });
        const box = h('input', { type: 'checkbox', change: async () => {
            box.disabled = true;
            said.textContent = '';
            try { await send(box.checked); } catch (e) {
                box.checked = !box.checked;
                said.textContent = ` Not saved: ${e.message}.`;
            }
            box.disabled = false;
        } });
        box.checked = message.example === true;
        line.hidden = true;
        line.append(box, ' Administrators may read this question and answer to improve the assistant. They don’t see your name.', said);
        offered().then((yes) => { line.hidden = !yes; });
        return line;
    }

    /** The button in the admin console. */
    function panel({ call }) {
        const said = h('p', { role: 'status' });
        const button = h('button', { type: 'button', class: 'btn', click: download }, 'Download them');

        async function download() {
            button.disabled = true;
            said.className = '';
            said.textContent = 'Reading…';
            const lines = [];
            let before = '', gone = 0;
            do {
                const r = await call('GET', `/ratings/examples?days=${DAYS}${before && `&before=${encodeURIComponent(before)}`}`);
                if (!r.ok) {
                    said.className = 'failed';
                    said.textContent = `Not downloaded: ${r.data?.detail || r.error || `HTTP ${r.status}`}`;
                    button.disabled = false;
                    return;
                }
                lines.push(...r.data.examples.map((e) => JSON.stringify(e)));
                gone += r.data.left_out;
                before = r.data.next;
            } while (before && lines.length < MOST);
            button.disabled = false;
            const left = gone ? ` ${gone} can't be read any more.` : '';
            if (!lines.length) { said.textContent = `There are none from the last ${DAYS} days.${left}`; return; }
            const url = URL.createObjectURL(new Blob([`${lines.join('\n')}\n`], { type: 'application/x-ndjson' }));
            h('a', { href: url, download: 'rated-answers.jsonl' }).click();
            setTimeout(() => URL.revokeObjectURL(url), 60_000);
            said.textContent = `${lines.length} in the file${before ? ', the newest. There are more' : ''}.${left}`;
        }

        return h('div', { class: 'rating-examples' }, h('h4', {}, 'Answers that people let you read'),
            h('p', {}, `Whoever rates an answer can let administrators read it with its question. The file has those of the last ${DAYS} days, without names, but with what people wrote. Keep it as safe as the conversations. That you read them is on record. Settings has the switch for it.`),
            button, said);
    }

    root.RatingExamples = { tick, panel };
})(window);
