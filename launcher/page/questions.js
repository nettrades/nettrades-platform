// =============================================================================
// FILE: launcher/page/questions.js
// PURPOSE:
//   A change that the assistant wants to make to a file waits here for the
//   person's yes or no (#645, ADR-050 decision 3).
//
//   It shows which file it is, where that is, and every line that goes or
//   comes, all from the NODE and never in the model's words. It doesn't take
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

    async function decide(q, allow) {
        shown = '';
        waiting = waiting.filter((other) => other.id !== q.id);
        draw();
        const r = await ask('nodeQuestionAnswer', q.id, allow);
        if (r.success) return;
        showToast(r.status === 404 ? 'That question wasn\'t waiting any more, so nothing was changed.' : `Your answer didn't arrive: ${reason(r)}. Without an answer nothing is changed.`, 'warning', 9000);
    }

    function draw() {
        const q = waiting[0];
        box.hidden = !q;
        if (!q) { shown = ''; fill(box); return; }
        more.textContent = waiting.length > 1 ? `${waiting.length - 1} more after this one.` : '';
        if (q.id === shown) return;
        shown = q.id;
        const who = q.program ? `“${TextChanges.revealName(q.program)}”, a program on this computer,` : 'The model';
        const yes = h('button', { type: 'button', class: 'btn btn-primary', id: 'question-yes', disabled: '', click: () => decide(q, true) }, 'Allow this change');
        setTimeout(() => { yes.disabled = false; }, READ_MS);
        fill(box,
            h('h2', {}, `${who} wants to ${q.new ? 'make a file' : 'change a file'}`),
            h('p', {}, h('strong', { class: 'mono' }, TextChanges.revealName(q.path)), h('br', {}), h('span', { class: 'muted mono' }, TextChanges.revealName(q.place))),
            q.runs && h('p', { class: 'warn-text' }, 'Opening a file of this kind can run it as a program. Allow it only when you know what it does.'),
            difference(q),
            h('div', { class: 'buttons' }, h('button', { type: 'button', class: 'btn', id: 'question-no', click: () => decide(q, false) }, 'Don\'t allow'), yes,
                h('span', { class: 'muted' }, `Without an answer by ${new Date(q.until).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}, nothing is changed.`)),
            more);
    }

    const show = (all) => { waiting = Array.isArray(all) ? all : []; draw(); };
    window.api.onNodeQuestions(show);
    ask('nodeQuestions').then((r) => { if (r.success && !waiting.length) show(r.questions); });
    return { show };
})();
