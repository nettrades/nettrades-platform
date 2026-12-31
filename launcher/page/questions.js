// =============================================================================
// FILE: launcher/page/questions.js
// PURPOSE:
//   A change that the assistant wants to make to a file waits here for the
//   person's yes or no (#645, ADR-050 decision 3), and so does a call of a
//   tool of a program that the person added (#646), and a change in a system of
//   the organisation (#293).
//
//   It shows which file it is, where that is, and every line that goes or
//   comes; or the program, the tool and everything that is sent to it. All of
//   it comes from the NODE, and says which words are the program's own. It doesn't take
//   the keyboard away from what the person is writing, and the button that
//   allows it works only after a moment, so nobody says yes by accident.
//   Each yes counts for the one change that is shown. No answer is a no.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, ask, reason, showToast, TextChanges */
/* exported Questions */

const Questions = (() => {
    const READ_MS = 1000; // before it can be allowed
    let waiting = [];
    const box = h('section', { class: 'questions', 'aria-label': 'A question to you', 'aria-live': 'assertive', hidden: '' });
    document.body.append(box);
    let shown = '';
    const more = h('p', { class: 'muted' });

    const MARK = { gone: '− ', new: '+ ', same: '  ' };
    const WORD = { gone: 'Taken out', new: 'Put in' };

    /** The lines, as text. */
    function difference(q) {
        const pieces = TextChanges.changes(q.before, q.after);
        if (!pieces.length) return h('p', { class: 'muted' }, 'The file is empty.');
        return h('div', { class: 'change mono', tabindex: '0', role: 'group', 'aria-label': 'What would change' }, pieces.map((p) => (p.kind === 'skip'
            ? h('div', { class: 'change-skip' }, `${p.count} lines stay as they are`)
            : h('div', { class: `change-${p.kind}` }, WORD[p.kind] && h('span', { class: 'unseen' }, `${WORD[p.kind]}: `),
                p.lines.map((line) => MARK[p.kind] + TextChanges.reveal(line)).join('\n')))));
    }

    const file = (q, who) => [h('h2', {}, `${who} wants to ${q.new ? 'make a file' : 'change a file'}`),
        h('p', {}, h('strong', { class: 'mono' }, TextChanges.revealName(q.path)), h('br', {}), h('span', { class: 'muted mono' }, TextChanges.revealName(q.place))),
        q.runs && h('p', { class: 'warn-text' }, 'Opening a file of this kind can run it as a program. Allow it only when you know what it does.'),
        difference(q)];

    /** A call of a program's tool: everything that is sent to it, letter for letter. */
    const tool = (q, who) => [h('h2', {}, `${who} wants to use “${TextChanges.revealName(q.use.title || q.use.tool)}” of ${q.use.server}`),
        q.use.description && h('p', { class: 'muted tool-says' }, `The program says about it: ${TextChanges.reveal(q.use.description)}`),
        /^\{\s*\}$/.test(q.use.arguments) ? h('p', {}, 'Nothing is sent with it.') : [h('p', {}, 'This is sent to it:'),
            h('pre', { class: 'change mono', tabindex: '0', role: 'group', 'aria-label': 'What is sent' }, q.use.arguments.split('\n').map(TextChanges.reveal).join('\n'))]];

    // The fields of a business system have names of ours (capabilities.py of the gateway).
    const label = (name) => { const words = TextChanges.revealName(name).replace(/_/g, ' '); return words.charAt(0).toUpperCase() + words.slice(1); };
    const value = (v) => (v === null || v === '' ? h('span', { class: 'muted' }, 'empty') : TextChanges.reveal(String(v)));

    /** A change in a system of the organisation: which record, and each field before and after. */
    const inSystem = (q) => [h('h2', {}, `The model wants to change something in ${TextChanges.revealName(q.system)}`),
        h('p', {}, h('strong', {}, TextChanges.revealName(q.title)), q.record && `: ${TextChanges.revealName(q.record.name)} (${q.record.id})`, h('br', {}), h('span', { class: 'muted mono' }, TextChanges.revealName(q.address))),
        h('div', { class: 'change', tabindex: '0', role: 'group', 'aria-label': 'What would change' },
            h('table', { class: 'change-fields' },
                h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, 'Field'), q.record && h('th', { scope: 'col' }, 'Now'), h('th', { scope: 'col' }, q.record ? 'After' : 'Value'))),
                h('tbody', {}, q.fields.map((f) => h('tr', {}, h('th', { scope: 'row' }, label(f.name)), q.record && h('td', { class: 'change-gone' }, value(f.old)), h('td', { class: 'change-new' }, value(f.new)))))))];

    async function decide(q, allow) {
        shown = '';
        waiting = waiting.filter((other) => other.id !== q.id);
        draw();
        const r = await ask('nodeQuestionAnswer', q.id, allow);
        if (r.success) return;
        showToast(r.status === 404 ? 'That question wasn\'t waiting any more, so nothing was done.' : `Your answer didn't arrive: ${reason(r)}. Without an answer nothing is done.`, 'warning', 9000);
    }

    function draw() {
        const q = waiting[0];
        box.hidden = !q;
        if (!q) { shown = ''; fill(box); return; }
        more.textContent = waiting.length > 1 ? `${waiting.length - 1} more after this one.` : '';
        if (q.id === shown) return;
        shown = q.id;
        const who = q.program ? `“${TextChanges.revealName(q.program)}”, a program on this computer,` : 'The model';
        const yes = h('button', { type: 'button', class: 'btn btn-primary', id: 'question-yes', disabled: '', click: () => decide(q, true) }, q.kind === 'tool' ? 'Allow this once' : 'Allow this change');
        setTimeout(() => { yes.disabled = false; }, READ_MS);
        const what = { tool, change: inSystem }[q.kind] || file;
        fill(box,
            what(q, who),
            h('div', { class: 'buttons' }, h('button', { type: 'button', class: 'btn', id: 'question-no', click: () => decide(q, false) }, 'Don\'t allow'), yes,
                h('span', { class: 'muted' }, `Without an answer by ${new Date(q.until).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}, nothing is ${q.kind === 'tool' ? 'done' : 'changed'}.`)),
            more);
    }

    const show = (all) => { waiting = Array.isArray(all) ? all : []; draw(); };
    window.api.onNodeQuestions(show);
    ask('nodeQuestions').then((r) => { if (r.success && !waiting.length) show(r.questions); });
    return { show };
})();
