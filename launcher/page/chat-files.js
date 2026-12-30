// =============================================================================
// FILE: launcher/page/chat-files.js
// PURPOSE:
//   "Look in my files" in the chat (#645): whether the model on this computer
//   may look into the folders that the person allowed, and what it looked at.
//
//   It is off at each start of the Launcher. The first time, the person
//   chooses the folders in the window of the operating system
//   (main/node-agent.js); later they are in Settings, Privacy. The NODE has the
//   rules, and asks nobody but its own list.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, ask, reason, action, showToast, switchTab, AgentView, ChatCode */
/* exported ChatFiles */

const ChatFiles = (() => {
    let wanted = false;
    let folders = []; // the names of the allowed ones

    /** Whether there is a folder to look into. Asks for one when there is none. */
    async function allowed() {
        const no = (why) => { if (why) showToast(`Not possible: ${why}`, 'error', 9000); return false; };
        let r = await ask('nodeAgentGet');
        if (r.success && !r.data.available) return no(r.data.why);
        if (r.success && !r.data.folders.length) r = await ask('nodeAgentAdd');
        if (!r.success) return no(reason(r));
        folders = r.data.folders.map((f) => f.name);
        return folders.length > 0;
    }

    /** The switch above the chat. can(): whether the chosen model is made for this. */
    function control(can) {
        const box = h('input', { type: 'checkbox', id: 'chat-files', change: async () => {
            wanted = box.checked && await allowed();
            draw();
        } });
        const names = action('', () => switchTab('privacy'), 'btn-plain', { title: 'Which folders these are, and what was looked at' });
        const el = h('span', { class: 'chat-files' },
            h('label', { title: 'The model may list, read and search the text files in folders that you choose. It changes nothing unless you allowed that in Settings, and then it asks you each time. Nothing leaves this computer.' }, 'Look in my files ', box), names);
        function draw() {
            el.hidden = !can();
            box.checked = wanted;
            names.hidden = !wanted;
            names.textContent = folders.join(', ');
        }
        draw();
        return { el, draw, on: () => wanted && Boolean(can()) };
    }

    /** What the model looked at, in order, above its answer: also while it does. */
    function steps(p, all) {
        if (!p.steps) {
            p.steps = h('ul', { class: 'message-steps', 'aria-label': 'What the model looked at' });
            p.text.before(p.steps);
        }
        for (const step of all.slice(p.steps.children.length)) p.steps.append(h('li', {}, AgentView.stepText(step), step.code && ChatCode.shown(step.code)));
    }

    /** What was looked at in the last 90 days, read when it is opened. */
    function record() {
        const list = h('ul', { class: 'plain', id: 'agent-calls' });
        const el = h('details', { id: 'agent-record', toggle: async () => {
            if (!el.open) return;
            const r = await ask('nodeAgentCalls');
            const lines = r.success ? r.data.calls.slice(0, 50).map((c) => `${new Date(c.at).toLocaleString()}: ${AgentView.callText(c)}`) : [`It can't be shown now: ${reason(r)}`];
            fill(list, (lines.length ? lines : ['Nothing in the last 90 days.']).map((line) => h('li', {}, line)));
        } }, h('summary', {}, 'What was looked at'), list);
        return el;
    }

    return { control, steps, record };
})();
