// =============================================================================
// FILE: launcher/main/question-loop.js
// PURPOSE:
//   Asks the NODE again and again which changes wait for the person's answer
//   (#645). The NODE answers when there is something new, or after 25 s, so
//   this costs next to nothing. As long as it is asked, the NODE knows that
//   somebody can answer; otherwise it refuses a change at once.
//
//   No Electron here: node-questions.js uses it, and the tests do.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const AGAIN_MS = 5000; // after an answer that wasn't one
const rest = (ms) => new Promise((r) => { setTimeout(r, ms).unref?.(); });

/**
 * ask(after) asks the NODE. show(questions) gets the list each time it is
 * another one. alive(): the same NODE still runs. here(): somebody can see it.
 */
async function watchQuestions({ ask, show, alive, here = () => true, wait = rest }) {
    let after = 0;
    while (alive()) {
        if (!here()) { await wait(AGAIN_MS); continue; }
        const r = await ask(after);
        if (!alive()) break;
        if (r.success && r.data && Array.isArray(r.data.questions)) {
            if (r.data.version !== after) show(r.data.questions);
            after = r.data.version;
            continue;
        }
        if (after) show([]); // they can't be answered now
        after = 0;
        // A NODE from before this, or one without its database, has no questions.
        if ([404, 501, 503].includes(r.status)) return;
        await wait(AGAIN_MS);
    }
    show([]);
}

module.exports = { watchQuestions };
