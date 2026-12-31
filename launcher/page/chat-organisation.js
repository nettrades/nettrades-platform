// =============================================================================
// FILE: launcher/page/chat-organisation.js
// PURPOSE:
//   "Ask my organisation's systems" above the chat (#829): whether the model
//   on this computer may look things up in the systems that the organisation
//   connected on its Coordinator.
//
//   The switch is there for somebody who is signed in, when an administrator
//   allows this and a system is connected for them. It is off at each start.
//   The Coordinator has the rules and looks at them for each question.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, ask, reason, showToast */
/* exported ChatOrganisation */

const ChatOrganisation = (() => {
    let wanted = false;
    let systems = []; // their titles, of the last look

    /** Looks what is connected. Gives why not, or ''. */
    async function look() {
        const r = await ask('connectedTools');
        if (!r.success) return reason(r);
        systems = [...new Set((r.tools || []).flatMap((t) => t.systems || []))];
        return systems.length ? '' : 'no system is connected for you';
    }

    /** The switch. can(): whether the chosen model is made for this. changed(): it was turned on or off. */
    function control(can, changed) {
        const box = h('input', { type: 'checkbox', id: 'chat-organisation', change: async () => {
            const why = box.checked ? await look() : '';
            if (why) showToast(`Not possible: ${why}`, 'error', 9000);
            wanted = box.checked && !why;
            draw();
            changed();
        } });
        const names = h('span', { class: 'muted' });
        const el = h('span', { class: 'chat-files' },
            h('label', { title: 'The model may look things up in the systems that your organisation connected, with your rights there. When it wants to change something in one, you see exactly what, and nothing happens without your yes. Your organisation has a record of each question and each change. The answers stay in this chat, on this computer.' }, 'Ask my organisation\'s systems ', box), names);
        function draw() {
            el.hidden = !can() || !(systems.length || wanted);
            box.checked = wanted;
            names.hidden = !wanted;
            names.textContent = systems.join(', ');
        }
        draw();
        look().then(draw);
        return { el, draw, on: () => wanted && Boolean(can()) };
    }

    return { control };
})();
