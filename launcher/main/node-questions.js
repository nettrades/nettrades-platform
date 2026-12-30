// =============================================================================
// FILE: launcher/main/node-questions.js
// PURPOSE:
//   What the assistant on this computer wants to do and may not do unasked, on
//   its way to the person, and the answer on its way back (#645). The page shows
//   them (page/questions.js). Somebody who looks at another program gets a
//   message from the operating system, without what is in the file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { Notification } = require('electron');
const { registerSafe, getWindow, send, logInfo } = require('./context');
const { nodeCall, withNodeError, onDaemon } = require('./node');
const { watchQuestions } = require('./question-loop');

const ID_RE = /^[0-9a-f]{32}$/;
let questions = [];
let message = null; // held, so that it isn't cleaned up before it is clicked

function show(all) {
    const known = new Set(questions.map((q) => q.id));
    questions = all;
    send('node-questions', all);
    if (all.some((q) => !known.has(q.id))) tell();
    if (!all.length && message) { message.close(); message = null; }
}

function tell() {
    const window = getWindow();
    if (!window || window.isFocused()) return;
    window.flashFrame(true);
    if (!Notification.isSupported()) return;
    message = new Notification({ title: 'NETTRADES asks you something', body: 'A model wants to do something on this computer. Nothing happens until you allow it.' });
    message.on('click', () => {
        if (window.isDestroyed()) return;
        if (window.isMinimized()) window.restore();
        window.show();
        window.focus();
    });
    message.show();
}

onDaemon((alive) => {
    watchQuestions({ ask: (after) => nodeCall((c) => c.questions(after)), show, alive, here: () => getWindow() !== null })
        .catch((e) => logInfo(`[node] the questions can't be shown: ${e.message}`));
});

registerSafe('node-questions', () => ({ success: true, questions }));

registerSafe('node-question-answer', async (_, id, allow) => {
    if (typeof id !== 'string' || !ID_RE.test(id) || typeof allow !== 'boolean') return { success: false, error: 'invalid answer' };
    return withNodeError(await nodeCall((c) => c.questionAnswer(id, allow)));
});
