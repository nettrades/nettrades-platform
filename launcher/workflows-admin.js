// =============================================================================
// FILE: launcher/workflows-admin.js
// PURPOSE:
//   The tab Workflows (#977): what people build, try, publish and run without
//   code. In the Launcher (Organisation), in the Coordinator's admin console, and
//   on the web page /workflows, which everybody has who is signed in:
//
//     WorkflowsAdmin.panel({ call })
//
//   This file has the list, and holds the parts together. Each part is a file:
//     workflow-outline.js   what a workflow is, without a page
//     workflow-canvas.js    the picture: cards, lines, the mouse and the keyboard
//     workflow-step.js      the settings of a step, and what a step gave
//     workflow-editor.js    building one
//     workflow-run.js       running one
//   The server says which kinds of steps there are, and has the examples. So a new
//   kind of step or a new example is a change in src/core only.
//
//   call(method, path, body, workspace) asks the Coordinator as the person who is
//   signed in. The image of the web pages holds a copy of this file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, ModelsAdmin, WorkflowCanvas, WorkflowEditor, WorkflowOutline, WorkflowRun */
/* exported WorkflowsAdmin */

(function (root) {
    'use strict';

    const { button, failure } = ModelsAdmin;
    const EMPTY = { format: 1, asks: [], steps: [] };
    const when = (at) => new Date(at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });

    /** Small icons of its steps. */
    function marks(steps) {
        const kinds = [];
        WorkflowOutline.walk(steps, (s) => kinds.push(s.kind));
        return h('span', { class: 'workflows-marks workflow-kinds', 'aria-hidden': 'true' }, kinds.slice(0, 6).map((k) => h('span', { 'data-kind': k, class: 'workflow-mark' }, WorkflowCanvas.icon(k))));
    }

    const tool = (name, sign, click) => h('button', { type: 'button', class: 'workflow-tool', 'aria-label': name, title: name, click }, WorkflowCanvas.icon(sign));

    function panel({ call: coordinator }) {
        let workspace = '';
        let places = []; // the person's workspaces: [id, name]
        const body = h('div', { class: 'workflows-body' });
        const says = h('p', { class: 'connections-status', role: 'status' });
        const el = h('section', { class: 'card connections-admin workflows-admin' }, body, says);

        // What the parts of the page share.
        const app = {
            el, // the panel: a dialog goes into it
            body, // what is shown now: the list, the editor or a run
            known: null, // what /steps says: the kinds of steps, the systems, the examples
            assistants: [], // for a step that lets one of them answer
            models: [],
            leave: async () => true, // whether the page may be left: asks about changes that aren't saved
            sure,
            when,
            tool, // a small button with one of the icons of workflow-canvas.js
            says, // what was done, or why not. The editor and a run show it over the picture
            call: (method, path, data) => coordinator(method, `/studio${path}`, data, workspace),
            say: (text, wrong = false) => { says.textContent = text; says.classList.toggle('failed', wrong); },
            list,
            open,
            begin: (one, version) => WorkflowRun.begin(app, one, version),
        };
        const { call, say } = app;

        /** Asks before something that can't be taken back. A promise of the answer. */
        function sure(question, yes, no) {
            return new Promise((answer) => {
                const dialog = h('dialog', { class: 'workflow-dialog', close: () => { dialog.remove(); answer(dialog.returnValue === 'yes'); } },
                    h('p', {}, question), h('div', { class: 'connections-buttons' }, button(no, () => dialog.close()), button(yes, () => dialog.close('yes'), 'danger')));
                el.append(dialog);
                dialog.showModal();
            });
        }

        async function refresh() {
            if (body.querySelector('.workflow-view')) return; // somebody is at work in it
            await list();
        }

        /** The person's workspaces, and what the editor has to know. */
        async function prepare() {
            const me = await coordinator('GET', '/identity/me');
            if (!me.ok) return me;
            places = Object.entries(me.data.workspace_names || {});
            if (!places.some(([id]) => id === workspace)) workspace = me.data.default_workspace_id || (places[0] || [''])[0];
            if (!places.length) return { ok: false, error: 'You are in no workspace yet. Your administrator can add you to one under People.' };
            const steps = await call('GET', '/workflows/steps');
            if (!steps.ok) return steps;
            app.known = steps.data;
            // Only for two lists of choices: the page doesn't wait for them.
            call('GET', '/assistants').then((r) => { if (r.ok) app.assistants = r.data.assistants; });
            coordinator('GET', '/v1/models', undefined, workspace).then((r) => { if (r.ok) app.models = r.data.data.map((m) => m.id); });
            return steps;
        }

        async function list() {
            app.leave = async () => true;
            el.append(says);
            const ready = await prepare();
            const [flows, runs] = ready.ok ? await Promise.all([call('GET', '/workflows'), call('GET', '/workflow-runs?limit=20')]) : [ready, ready];
            if (!flows.ok || !runs.ok) { body.replaceChildren(h('h3', {}, 'Workflows')); return say(`Workflows can't be shown: ${failure(flows.ok ? runs : flows)}`, true); }
            const all = flows.data.workflows;
            const where = h('select', { 'aria-label': 'Workspace', change: () => { workspace = where.value; list(); } }, places.map(([id, name]) => h('option', { value: id }, name)));
            where.value = workspace;
            const create = (from) => WorkflowEditor.open(app, { ...from, mine: true });
            const unsaved = WorkflowEditor.unsaved();
            const cards = h('ul', { class: 'workflows-cards' }, all.map(tile));
            body.replaceChildren(
                h('div', { class: 'workflows-head' },
                    h('div', {}, h('h3', {}, 'Your workflows'), h('p', { class: 'connections-hint' }, 'Steps that the AI does one after the other: ask a model, look in documents, ask a system. A workflow reads what the person who runs it may read, and changes nothing.')),
                    h('div', { class: 'connections-buttons' }, places.length > 1 && where, button('New workflow', () => create({ name: '', about: '', workflow: EMPTY }), 'primary'))),
                unsaved && h('p', { class: 'workflows-unsaved' }, h('span', {}, `“${unsaved.name || 'A new workflow'}” has changes that aren't saved.`),
                    button('Go on with it', () => WorkflowEditor.open(app, unsaved), 'primary'), button('Forget them', () => { WorkflowEditor.forget(); list(); })) || '',
                all.length ? cards : h('div', { class: 'workflows-none' }, h('strong', {}, 'No workflow yet'), h('p', {}, 'Begin with one of these, or with an empty one.')),
                more(flows.data.next, (next) => call('GET', `/workflows?before=${next}`), (d) => d.workflows, cards, tile) || '',
                h('h4', {}, 'Ready to begin with'),
                h('ul', { class: 'workflows-cards' }, app.known.examples.map((r) => h('li', {}, h('button', { type: 'button', class: 'workflows-card', click: () => create(r) }, marks(r.workflow.steps), h('strong', {}, r.name), h('span', {}, r.about))))),
                h('h4', {}, 'Your last runs'),
                lastRuns(runs.data, (id) => (all.find((w) => w.assistant_id === id) || {}).name));
            return say('');
        }

        /** "More", when the server has more. It goes away with the last page. */
        function more(next, get, entries, into, show) {
            if (!next) return null;
            const press = button('More', async () => {
                const r = await get(next);
                if (!r.ok) { say(failure(r), true); return; }
                into.append(...entries(r.data).map(show));
                if (r.data.next) next = r.data.next; else press.remove();
            });
            return press;
        }

        function lastRuns({ runs, next }, nameOf) {
            if (!runs.length) return h('p', { class: 'connections-hint' }, 'None yet. Only you see your runs.');
            const row = (r) => h('li', { class: 'connections-row' },
                h('span', {}, h('span', { class: `workflows-state is-${r.state}` }, WorkflowRun.STATES[r.state]), ' ', nameOf(r.assistant_id) || 'A workflow', h('small', {}, `${when(r.begun_at)}${r.why && r.state === 'failed' ? ` · ${r.why}` : ''}`)),
                button('Look', () => WorkflowRun.open(app, r.run_id)));
            const rows = h('ul', { class: 'connections-list' }, runs.map(row));
            return h('div', {}, rows, more(next, (b) => call('GET', `/workflow-runs?limit=20&before=${b}`), (d) => d.runs, rows, row));
        }

        function tile(w) {
            const state = w.latest > w.version && w.mine ? `Version ${w.version} runs, version ${w.latest} isn't published` : `Version ${w.version}`;
            return h('li', {}, h('div', { class: 'workflows-card' },
                h('strong', {}, w.name), h('span', {}, w.about || 'No description'),
                h('small', {}, [state, w.mine ? (w.shared === 'workspace' ? 'Shared in the workspace' : 'Only for you') : `From ${w.owner_name || 'a colleague'}`].join(' · ')),
                h('span', { class: 'connections-buttons' }, button('Run', () => open(w.assistant_id, true), 'primary'), button(w.mine ? 'Change' : 'Look', () => open(w.assistant_id)))));
        }

        /** Opens one. Its owner gets the newest version, also when it isn't published. */
        async function open(id, run = false) {
            say('');
            let one = await call('GET', `/workflows/${id}`);
            if (one.ok && !run && one.data.mine && one.data.latest > one.data.version) one = await call('GET', `/workflows/${id}?version=${one.data.latest}`);
            if (!one.ok) return say(failure(one), true);
            return run ? app.begin(one.data, one.data.version) : WorkflowEditor.open(app, one.data);
        }

        return Object.assign(el, { refresh });
    }

    const api = { panel };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.WorkflowsAdmin = api;
}(typeof window === 'undefined' ? this : window));
