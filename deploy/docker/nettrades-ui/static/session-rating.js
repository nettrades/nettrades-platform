// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/session-rating.js
// PURPOSE:
//   "How is this session going?" in the chat (#609): Bad, Fine or Good, above
//   the box for the next question. It doesn't cover anything, and nobody has
//   to answer.
//
//     SessionRating.after(conversation)   // after each answer
//     SessionRating.show(id)              // this conversation is open now
//
//   The page asks the Coordinator only after MANY answers in one
//   conversation, and the Coordinator says whether it is time: at most once in
//   the days that the administrator set, and never for somebody who turned it
//   off, here or in the menu. Only the word and the IDs of the answers are
//   sent, never a question or an answer.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, state, Experts */

(function (root) {
    'use strict';

    const MANY = 3; // answers, before there is something to say
    const MOST = 50; // IDs that the Coordinator takes
    const WORDS = [['bad', 'Bad'], ['fine', 'Fine'], ['good', 'Good']];
    const THANKS = 4000; // ms

    const box = document.getElementById('session-rating');
    let done = false; // this page has asked the Coordinator
    let about = null; // the ID of the conversation that the question is about

    const close = () => { box.replaceChildren(); box.hidden = true; about = null; };
    /** The question belongs to one conversation, so it is hidden while another is open. */
    const show = (id) => { box.hidden = !about || id !== about; };

    /** Says something in the place of the question, and goes away. */
    function say(text) {
        box.replaceChildren(h('span', {}, text));
        setTimeout(close, THANKS);
    }

    function ask(requests) {
        const button = (text, click, more = {}) => h('button', { type: 'button', click, ...more }, text);
        const rate = async (rating) => {
            try {
                await Experts.call('POST', '/ratings/sessions', { rating, requests: requests() });
                say('Thank you.');
            } catch (e) { say(`Not saved: ${e.message}.`); }
        };
        const never = async () => {
            try {
                await Experts.call('PUT', '/ratings/session', { wanted: false });
                say('You won’t be asked again. The menu ⚙️ turns it on.');
                setTick(false);
            } catch (e) { say(`Not saved: ${e.message}.`); }
        };
        box.setAttribute('aria-label', 'How is this session going?');
        box.replaceChildren(h('span', {}, 'How is this session going?'),
            ...WORDS.map(([value, text]) => button(text, () => rate(value), { class: 'session-word' })),
            button('Don’t ask me', never, { class: 'session-never' }),
            button('✕', close, { title: 'Not now', 'aria-label': 'Not now' }));
    }

    /** After an answer in the conversation that is open. */
    async function after(conv) {
        const requests = () => conv.messages.filter((m) => m.role === 'assistant' && m.content && m.request).map((m) => m.request).slice(-MOST);
        if (done || !document.body.dataset.user || requests().length < MANY) return;
        done = true;
        try {
            const { ask: now } = await Experts.call('POST', '/ratings/session/ask');
            if (!now) return;
            ask(requests);
            about = conv.id;
            show(state.currentId); // another one may have been opened meanwhile
        } catch { /* the chat works without it */ }
    }

    // The tick in the menu. It is read when the menu opens for the first time.
    const tick = document.getElementById('session-ask');
    const line = document.getElementById('session-ask-line');
    const setTick = (wanted) => { tick.checked = wanted; };
    async function readChoice() {
        try {
            const choice = await Experts.call('GET', '/ratings/session');
            setTick(choice.wanted);
            line.hidden = !choice.ask_days; // the administrator turned it off
        } catch { /* the line stays away */ }
    }
    if (document.body.dataset.user) document.getElementById('settings-toggle').addEventListener('click', readChoice, { once: true });
    tick.addEventListener('change', async () => {
        try { setTick((await Experts.call('PUT', '/ratings/session', { wanted: tick.checked })).wanted); } catch { setTick(!tick.checked); }
    });

    root.SessionRating = { after, show };
})(window);
