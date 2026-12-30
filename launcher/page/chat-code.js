// =============================================================================
// FILE: launcher/page/chat-code.js
// PURPOSE:
//   "Calculate with code" above the chat (#648): the model writes a few lines
//   of Python, the NODE runs them in a sandbox, and the answer uses what they
//   print. The person can open each piece of code under the step.
//
//   The rules and the sandbox are in the NODE (internal/python).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, ask, reason, showToast, TextChanges */
/* exported ChatCode */

const ChatCode = (() => {
    /** The switch. can(): whether the chosen model is made for this. */
    function control(can) {
        let wanted = false;
        const box = h('input', { type: 'checkbox', id: 'chat-code', change: async () => {
            wanted = box.checked && await possible();
            draw();
        } });
        const el = h('span', { class: 'chat-files' }, h('label', { title: 'The model writes small programs to calculate, count and work through tables, and they run on this computer. They are shut off from your files, your programs and the internet. With “Look in my files” on, they get copies of the files that the question needs.' }, 'Calculate with code ', box));
        async function possible() {
            const r = await ask('nodeAgentGet');
            const code = r.success && r.data.python;
            if (code && code.available) return true;
            showToast(`Not possible: ${!r.success ? reason(r) : code ? code.why : 'this NODE is too old for it. Update it first, in Settings, Updates'}`, 'error', 9000);
            return false;
        }
        function draw() {
            el.hidden = !can();
            box.checked = wanted;
        }
        draw();
        return { el, draw, on: () => wanted && Boolean(can()) };
    }

    /** The code of a step, closed at first. */
    const shown = (code) => h('details', { class: 'message-code' }, h('summary', {}, 'Show the code'), h('pre', { tabindex: '0' }, TextChanges.reveal(code)));

    return { control, shown };
})();
