// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/web-chat.js
// PURPOSE:
//   The button for a chat that searches the web (#283), and the line that says
//   what such a chat is. The Coordinator (src/core/web_search.py) decides
//   whether the web is searched, and refuses what doesn't belong there.
//
//   A chat is one that searches or it isn't, from its first question on.
//   Documents, files, projects, assistants and memory aren't offered in it, so
//   nothing of the organisation can get out through a search. The button turns
//   an empty chat into one; beside a chat with messages it begins a new one.
//
//     WebChat.load(workspace)      asks whether it is allowed there
//     WebChat.show(conv, possible) the button and the line for this chat
//     WebChat.onPress(act)         what the button does
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, Conversations */

(function (root) {
    'use strict';

    const button = document.getElementById('web-btn');
    const here = document.getElementById('web-here');
    let allowed = false;
    let asked = 0;
    let last = [null, false];

    /** possible: whether this chat is one that could be kept on the Coordinator. */
    function show(conv, possible) {
        last = [conv, possible];
        const web = Boolean(conv?.web);
        button.hidden = !web && !(allowed && possible);
        button.setAttribute('aria-pressed', String(web));
        here.hidden = !web;
        here.replaceChildren(web ? h('span', { title: 'Your question goes to a search service, so leave out what is confidential. Documents, files, projects and memory are not used here.' }, '🌐 Web chat: your question leaves the organisation') : '');
    }

    /** Where it isn't allowed, or the Coordinator is too old for it, there is no button. */
    async function load(workspace) {
        const mine = ++asked;
        let answer = null;
        try { answer = await Conversations.call('GET', '/web', undefined, workspace); } catch { /* no button */ }
        if (mine !== asked) return; // another workspace was chosen meanwhile
        allowed = answer?.allowed === true;
        show(...last);
    }

    root.WebChat = Object.freeze({ load, show, onPress: (act) => button.addEventListener('click', act) });
}(window));
