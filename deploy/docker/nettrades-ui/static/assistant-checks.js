// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/assistant-checks.js
// PURPOSE:
//   The checks of an assistant (#288), for the dialog of assistants.js:
//   questions that a new version answers before it is used. The Coordinator
//   asks them and decides (src/core/assistant_checks.py).
//
//     AssistantChecks.field(checks)      the part of the form where a person
//                                        writes them: { element, value() }
//     AssistantChecks.results(one, { call, say, goOn })
//                                        how each of them went, and run() to ask
//                                        them now, one after the other. goOn()
//                                        says whether the person still looks
//
//   Texts are set as text (dom.js), never read as HTML.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const MOST = 20; // as the Coordinator has it
    const button = (text, click, look = '', more = {}) => h('button', { type: 'button', class: look, click, ...more }, text);
    const lines = (text) => text.value.split('\n').map((s) => s.trim()).filter(Boolean);

    function field(now) {
        const rows = h('div', {});
        const add = button('Add a check', () => { one({}).focus(); count(); });
        const summary = h('summary', {});
        const cards = () => [...rows.children];
        const count = () => {
            const n = cards().length;
            summary.textContent = n ? `Checks (${n})` : 'Checks';
            add.hidden = n >= MOST;
        };
        function one({ question = '', says = [], never = [], names_passage: names = false }) {
            const text = (label, value, hint, more = {}) => {
                const input = h('textarea', { rows: 2, ...more });
                input.value = value;
                return [input, h('label', {}, h('span', {}, label), hint && h('small', {}, hint), input)];
            };
            const [asks, asksLabel] = text('Question', question, '', { maxlength: 2000 });
            const [must, mustLabel] = text('The answer says', says.join('\n'), 'One on each line, and all of them. If there are several ways to say it, put | between them: three months | 3 months');
            const [not, notLabel] = text('The answer never says', never.join('\n'), 'One on each line.');
            const passage = h('input', { type: 'checkbox' });
            passage.checked = names;
            const card = h('fieldset', { class: 'assistants-check' }, asksLabel, mustLabel, notLabel,
                h('label', { class: 'assistants-tick' }, passage, 'It names the passage of a document'),
                button('Remove this check', () => { card.remove(); count(); add.focus(); }));
            card.value = () => ({ question: asks.value.trim(), says: lines(must), never: lines(not), names_passage: passage.checked });
            rows.append(card);
            return asks;
        }
        now.forEach(one);
        count();
        const element = h('details', { class: 'assistants-checks' }, summary,
            h('p', {}, 'Questions with what a good answer says. A new version answers them first, and it is used only when all have passed. Until then the version before it goes on answering.'), rows, add);
        element.open = now.length > 0;
        return { element, value: () => cards().map((c) => c.value()) };
    }

    function results(one, { call, say, goOn }) {
        const { assistant_id: id, version, checks } = one;
        const known = new Map((one.outcomes || []).map((o) => [o.number, o]));
        const rows = checks.map(() => h('li', {}));
        function draw(i, asking = false) {
            const o = known.get(i + 1);
            const state = asking ? 'Asking…' : !o ? 'Not asked yet' : o.passed ? '✓ Passed' : '✗ Not passed';
            rows[i].replaceChildren(h('div', {}, h('strong', {}, checks[i].question), h('span', { class: o && !o.passed && !asking ? 'failed' : '' }, state),
                ...(o && !asking ? o.wrong.map((w) => h('span', {}, w)) : []),
                ...(o && !asking ? [h('details', {}, h('summary', {}, 'The answer'), h('p', { class: 'assistants-answer' }, o.answer || 'There is none.'))] : [])));
        }
        checks.forEach((_, i) => draw(i));

        /** Asks all of them. Returns the version in use, or null when it broke off. */
        async function run() {
            let inUse = one.in_use;
            known.clear();
            checks.forEach((_, i) => draw(i));
            for (let i = 0; i < checks.length; i += 1) {
                say(`Question ${i + 1} of ${checks.length}. You can close this window: what has been answered stays, and you can go on later.`);
                draw(i, true);
                try {
                    const o = await call('POST', `/${id}/versions/${version}/checks/${i + 1}`);
                    known.set(i + 1, o);
                    inUse = o.in_use;
                } catch (e) {
                    draw(i);
                    if (goOn()) say(`Question ${i + 1} was not answered: ${e.message}. Try again.`, true);
                    return null;
                }
                draw(i);
                if (!goOn()) return null;
            }
            const bad = [...known.values()].filter((o) => !o.passed).length;
            const passed = bad ? `${bad} of ${checks.length} didn't pass.` : 'All passed.';
            const now = inUse === version ? `Version ${version} is in use.` : bad ? `Version ${inUse} goes on answering. Change the assistant, or the check if it asks for the wrong thing.` : `Version ${inUse} is in use, because there is a newer one.`;
            say(`${passed} ${now}`, bad > 0);
            return inUse;
        }
        return { element: h('ul', { class: 'assistants-list' }, rows), run };
    }

    root.AssistantChecks = Object.freeze({ field, results });
}(window));
