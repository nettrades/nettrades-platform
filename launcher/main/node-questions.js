// =============================================================================
// FILE: launcher/main/node-questions.js
// PURPOSE:
//   What the assistant on this computer wants to do and may not do unasked, on
//   its way to the person, and the answer on its way back (#645). The page shows
//   them (page/questions.js). Somebody who looks at another program gets a
//   message from the operating system, without what is in the file.
//   askPerson() puts a question of the Launcher itself among them: a change in
//   a system of the organisation (#293, connected-changes.js).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const crypto = require('node:crypto');
const { Notification } = require('electron');
const { registerSafe, getWindow, send, logInfo } = require('./context');
const { nodeCall, withNodeError, onDaemon } = require('./node');
const { watchQuestions } = require('./question-loop');

const ID_RE = /^[0-9a-f]{32}$/;
let questions = []; // all that wait
let ofNode = [];
const own = new Map(); // id: { question, end }
let message = null; // held, so that it isn't cleaned up before it is clicked

function show() {
    const all = [...ofNode, ...[...own.values()].map((o) => o.question)];
    const known = new Set(questions.map((q) => q.id));
    questions = all;
    send('node-questions', all);
    const news = all.find((q) => !known.has(q.id));
    if (news) tell(news.kind === 'change' ? 'in a system of your organisation' : 'on this computer');
    if (!all.length && message) { message.close(); message = null; }
}

/**
 * A promise of whether the person allows this: { kind, until, ... } as the
 * page shows it. No answer until then is a no, and so are Stop and a Launcher
 * without a window.
 */
function askPerson(question, signal) {
    if (!getWindow() || signal.aborted) return Promise.resolve(false);
    const id = crypto.randomBytes(16).toString('hex');
    return new Promise((resolve) => {
        const stop = () => end(false);
        const late = setTimeout(stop, Math.max(0, Date.parse(question.until) - Date.now()));
        function end(allowed) {
            if (!own.delete(id)) return;
            clearTimeout(late);
            signal.removeEventListener('abort', stop);
            show();
            resolve(allowed);
        }
        own.set(id, { question: { ...question, id }, end });
        signal.addEventListener('abort', stop, { once: true });
        show();
    });
}

function tell(where) {
    const window = getWindow();
    if (!window || window.isFocused()) return;
    window.flashFrame(true);
    if (!Notification.isSupported()) return;
    message = new Notification({ title: 'NETTRADES asks you something', body: `A model wants to do something ${where}. Nothing happens until you allow it.` });
    message.on('click', () => {
        if (window.isDestroyed()) return;
        if (window.isMinimized()) window.restore();
        window.show();
        window.focus();
    });
    message.show();
}

onDaemon((alive) => {
    watchQuestions({ ask: (after) => nodeCall((c) => c.questions(after)), show: (all) => { ofNode = all; show(); }, alive, here: () => getWindow() !== null })
        .catch((e) => logInfo(`[node] the questions can't be shown: ${e.message}`));
});

registerSafe('node-questions', () => ({ success: true, questions }));

registerSafe('node-question-answer', async (_, id, allow) => {
    if (typeof id !== 'string' || !ID_RE.test(id) || typeof allow !== 'boolean') return { success: false, error: 'invalid answer' };
    if (own.has(id)) { own.get(id).end(allow); return { success: true }; }
    return withNodeError(await nodeCall((c) => c.questionAnswer(id, allow)));
});

module.exports = { askPerson };
