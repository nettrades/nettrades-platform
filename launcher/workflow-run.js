// =============================================================================
// FILE: launcher/workflow-run.js
// PURPOSE:
//   Running a workflow (#977): the questions at the start, and the run in the
//   picture of its workflow, with what each step gave beside it.
//
//     WorkflowRun.begin(app, workflow, version)
//     WorkflowRun.open(app, runId)
//
//   app is what the parts of the page share (workflows-admin.js). The page looks
//   again while a run goes on, and stops when somebody leaves it. The run goes on
//   without the page.
//
//   A run has the rights of the person who begins it, and only that person sees
//   it. The image of the web pages holds a copy of this file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, ModelsAdmin, WorkflowCanvas, WorkflowOutline, WorkflowStep */
/* exported WorkflowRun */

(function (root) {
    'use strict';

    const { button, failure } = ModelsAdmin;
    const LOOK_AGAIN = 1500; // while a run is going on
    const ENDED = ['done', 'failed', 'stopped'];
    const STATES = { queued: 'Waits for its turn', running: 'Running', held: 'Waits: an administrator has stopped the agents', done: 'Done', failed: 'Failed', stopped: 'Stopped' };
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

    /** What the cards show of a run: { step: { state, why } }. A step inside a loop has many results: the last one counts. */
    function statesOf(run) {
        const found = {};
        // A step that was at work when the run ended didn't get to its end.
        const over = ENDED.includes(run.state);
        for (const s of run.steps) found[s.step] = { state: over && s.state === 'running' ? 'stopped' : s.state, why: s.why && s.state !== 'failed' ? { yes: 'Yes', no: 'No' }[s.why] || s.why : '' };
        return found;
    }

    /** Asks for what the workflow needs, and begins it. */
    async function begin(app, one, version) {
        const { call, say } = app;
        say('');
        const asks = one.workflow.asks || [];
        const send = async (input) => {
            const r = await call('POST', `/workflows/${one.assistant_id}/runs`, { input, version });
            if (!r.ok) return say(failure(r), true);
            return open(app, r.data.run_id, one);
        };
        if (!asks.length) return send({});
        const inputs = asks.map((a) => h('textarea', { rows: 2, ...(a.needed && { required: '' }), 'aria-label': a.label }));
        const dialog = h('dialog', { class: 'workflow-dialog', close: () => dialog.remove() }, h('form', { method: 'dialog', submit: () => send(Object.fromEntries(asks.map((a, n) => [a.name, inputs[n].value]))) },
            h('h3', {}, one.name), asks.map((a, n) => h('label', {}, h('span', {}, a.label, !a.needed && ' (if you like)'), inputs[n])),
            h('div', { class: 'connections-buttons' }, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Run'), button('Cancel', () => dialog.close()))));
        app.el.append(dialog);
        dialog.showModal();
        return undefined;
    }

    /** One run, in the picture of its workflow. from: the workflow, when it is known. */
    async function open(app, runId, from) {
        const { body, call, list, say, tool, known } = app;
        const first = await call('GET', `/workflow-runs/${runId}`);
        if (!first.ok) return say(failure(first), true);
        let run = first.data;
        let one = from;
        if (!one) {
            const r = await call('GET', `/workflows/${run.assistant_id}?version=${run.version}`);
            if (!r.ok) return say(`This version of the workflow can't be read: ${failure(r)}`, true);
            one = r.data;
        }
        app.leave = async () => true;
        let timer = null;
        let selected = null;
        const state = h('span', { class: 'workflows-state' });
        const side = h('aside', { class: 'workflow-side', 'aria-label': 'What came out' });
        const stop = button('Stop', async () => { const r = await call('POST', `/workflow-runs/${runId}/stop`, {}); if (!r.ok) say(failure(r), true); look(); });
        const canvas = WorkflowCanvas.make({ select: (id) => { selected = id; draw(); results(); }, open: () => {}, add: () => {}, move: () => {}, start: () => { selected = 'start'; draw(); results(); }, command: () => {} });
        const again = button('Run again', () => begin(app, one, run.version));
        body.replaceChildren(h('div', { class: 'workflow-editor' },
            h('header', { class: 'workflow-bar' }, button('← All workflows', list), h('strong', { class: 'workflow-name' }, one.name), state,
                h('span', { class: 'connections-buttons' }, stop, again, button('Open the workflow', () => app.open(run.assistant_id)))),
            h('div', { class: 'workflow-main' }, h('div', { class: 'workflow-stage' }, canvas.el, app.says, h('div', { class: 'workflow-tools' }, tool('Smaller', 'smaller', () => canvas.zoom(1 / 1.2)), tool('Larger', 'larger', () => canvas.zoom(1.2)), tool('Show everything', 'fit', canvas.fit))), side)));

        const draw = () => canvas.draw(one.workflow, { selected, locked: true, states: statesOf(run), about: (s) => WorkflowStep.about(s, one.workflow, known.systems) });
        function results() {
            const last = one.workflow.steps.at(-1).id;
            if (selected === 'start') {
                side.replaceChildren(h('h4', {}, 'What was filled in'), WorkflowStep.result(Object.fromEntries(one.workflow.asks.map((a) => [a.label, run.given[a.name]]))));
                return;
            }
            const id = selected || (ENDED.includes(run.state) ? run.why_step || last : null);
            const mine = run.steps.filter((s) => s.step === id);
            const { step } = (id && WorkflowOutline.find(one.workflow, id)) || {};
            side.replaceChildren(h('h4', {}, !selected && run.state === 'done' ? 'The result' : step ? step.title : 'It is at work'),
                ...(!step ? [h('p', { class: 'workflow-quiet' }, 'You can leave this page: it goes on. Choose a step to see what it gave.')]
                    : mine.length ? mine.map((s) => h('div', { class: 'workflow-result' }, mine.length > 1 && h('small', {}, `Entry ${s.place.split('/').slice(1).map((n) => Number(n) + 1).join('.')}`),
                        s.state === 'failed' ? h('p', { class: 'failed' }, s.why) : s.state === 'done' ? WorkflowStep.result(s.result) : h('p', { class: 'workflow-quiet' }, ENDED.includes(run.state) ? 'It was stopped.' : s.why ? `At work: ${s.why}` : 'At work …')))
                        : [h('p', { class: 'workflow-quiet' }, ENDED.includes(run.state) ? 'This step wasn\'t needed.' : 'Its turn hasn\'t come yet.')]));
        }
        function show() {
            state.textContent = STATES[run.state];
            state.className = `workflows-state is-${run.state}`;
            stop.hidden = ENDED.includes(run.state);
            again.hidden = !stop.hidden;
            say(run.state === 'failed' ? `It ended: ${run.why}` : '', run.state === 'failed');
            draw();
            results();
        }
        async function look() {
            clearTimeout(timer);
            const r = await call('GET', `/workflow-runs/${runId}`);
            if (!canvas.el.isConnected) return;
            if (r.ok && !same(r.data, run)) { run = r.data; show(); }
            // One answer that didn't come doesn't end the looking.
            if (!ENDED.includes(run.state)) timer = setTimeout(look, LOOK_AGAIN);
        }
        show();
        if (!ENDED.includes(run.state)) timer = setTimeout(look, LOOK_AGAIN);
        return undefined;
    }

    const api = { STATES, begin, open, statesOf };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.WorkflowRun = api;
}(typeof window === 'undefined' ? this : window));
