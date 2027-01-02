// =============================================================================
// FILE: launcher/workflows-admin.js
// PURPOSE:
//   The tab Workflows (#977): what people build, try, publish and run without
//   code. For the Launcher (Organisation) and the Coordinator's admin console:
//     WorkflowsAdmin.panel({ call })
//
//   THREE PAGES in one panel: the list with the runs (list), the picture with the
//   settings of a step (edit), and one run in the same picture (run). Another
//   file does each part: workflow-outline.js knows what a workflow is,
//   workflow-canvas.js draws it, and workflow-step.js asks for the settings.
//
//   SAVED, TRIED, PUBLISHED. Saving makes a new version that only its owner can
//   run. Publishing says that this version runs when somebody begins it. Every
//   change is checked by the server while somebody works (/check), and what is
//   wrong is marked on its card. Saving needs no perfect workflow in the
//   picture, but a right one: the server says which step isn't.
//
//   A run has the rights of the person who begins it, and only that person sees
//   it, here too.
//
//   call(method, path, body, workspace) asks the Coordinator, as in the other
//   panels. The image of the web pages holds a copy of this file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, ModelsAdmin, WorkflowCanvas, WorkflowOutline, WorkflowStep */
/* exported WorkflowsAdmin */

(function (root) {
    'use strict';

    const { button, failure } = ModelsAdmin;
    const LOOK_AGAIN = 1500; // while a run is going on
    const CHECK_AFTER = 500; // after the last change
    const ENDED = ['done', 'failed', 'stopped'];
    const STATES = { queued: 'Waits for its turn', running: 'Running', held: 'Waits: an administrator has stopped the agents', done: 'Done', failed: 'Failed', stopped: 'Stopped' };
    const IDS = { ask: 'answer', documents: 'passages', system: 'entries', if: 'choice', for_each: 'each' };
    const EMPTY = { format: 1, asks: [], steps: [] };
    // To begin with. Nothing in them needs a system that isn't connected.
    const READY = [
        {
            name: 'Answer from our documents', about: 'Looks in your documents and writes an answer that names where it found it.',
            workflow: {
                format: 1, asks: [{ name: 'question', label: 'What would you like to know?', needed: true }], steps: [
                    { id: 'passages', kind: 'documents', v: 1, title: 'Look in our documents', question: '{{input.question}}' },
                    {
                        id: 'found', kind: 'if', v: 1, title: 'Found something?', value: '{{passages.count}}', is: 'more', than: '0',
                        steps: [{ id: 'answer', kind: 'ask', v: 1, title: 'Write the answer', instructions: 'Answer {{input.question}} from {{passages}}, in a few sentences. Name the document for each fact.' }],
                        otherwise: [{ id: 'sorry', kind: 'ask', v: 1, title: 'Say so', instructions: 'Say kindly that the documents don\'t answer this, and suggest other words to search for. The question was: {{input.question}}' }],
                    }],
            },
        },
        {
            name: 'Sort a message', about: 'Reads a message, says what it is about, and drafts a reply.',
            workflow: {
                format: 1, asks: [{ name: 'message', label: 'The message', needed: true }], steps: [
                    { id: 'sorted', kind: 'ask', v: 1, title: 'What is it about?', instructions: 'Sort this message: {{input.message}}', gives: { fields: { topic: 'complaint, order, invoice or other', urgent: 'yes or no' }, list: false } },
                    { id: 'reply', kind: 'ask', v: 1, title: 'Draft a reply', instructions: 'Write a short, friendly reply to {{input.message}}. It is about {{sorted.topic}}. Promise nothing.' }],
            },
        },
    ];

    const when = (at) => new Date(at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

    /** What the cards show of a run: { step: { state, why } }. A step inside a loop has many results: the last one counts. */
    function statesOf(run) {
        const found = {};
        for (const s of run.steps) found[s.step] = { state: s.state, why: s.why && s.state !== 'failed' ? { yes: 'Yes', no: 'No' }[s.why] || s.why : '' };
        return found;
    }

    function panel({ call: ask }) {
        let workspace = '';
        let places = []; // the person's workspaces: [id, name]
        let known = null; // what /steps says: the kinds and the systems
        let assistants = [];
        let models = [];
        let timer = null;
        let leave = () => true; // whether the page may be left: asks about changes that aren't saved
        const call = (method, path, body) => ask(method, `/studio${path}`, body, workspace);
        const body = h('div', { class: 'workflows-body' });
        const says = h('p', { class: 'connections-status', role: 'status' });
        const el = h('section', { class: 'card connections-admin workflows-admin' }, body, says);
        const say = (text, wrong = false) => { says.textContent = text; says.classList.toggle('failed', wrong); };
        const stopLooking = () => { clearTimeout(timer); timer = null; };
        const kindOf = (name) => known.kinds.find((k) => k.kind === name);
        const tool = (name, sign, click) => h('button', { type: 'button', class: 'workflow-tool', 'aria-label': name, title: name, click }, sign);

        // ---------------------------------------------------------------------
        // The list
        // ---------------------------------------------------------------------
        async function refresh() {
            if (body.querySelector('.workflow-view')) return; // somebody is at work in it
            await list();
        }

        async function prepare() {
            const me = await ask('GET', '/identity/me');
            if (!me.ok) return me;
            places = Object.entries(me.data.workspace_names || {});
            if (!places.some(([id]) => id === workspace)) workspace = me.data.default_workspace_id || (places[0] || [''])[0];
            if (!places.length) return { ok: false, error: 'You are in no workspace yet. Your administrator can add you to one under People.' };
            const steps = await call('GET', '/workflows/steps');
            if (!steps.ok) return steps;
            known = steps.data;
            return steps;
        }

        async function list() {
            stopLooking();
            leave = () => true;
            const ready = await prepare();
            if (!ready.ok) { body.replaceChildren(h('h3', {}, 'Workflows')); return say(`Workflows can't be shown: ${failure(ready)}`, true); }
            const [flows, runs] = await Promise.all([call('GET', '/workflows'), call('GET', '/workflow-runs?limit=20')]);
            if (!flows.ok || !runs.ok) return say(`Workflows can't be shown: ${failure(flows.ok ? runs : flows)}`, true);
            const all = flows.data.workflows;
            const where = h('select', { 'aria-label': 'Workspace', change: () => { workspace = where.value; list(); } }, places.map(([id, name]) => h('option', { value: id }, name)));
            where.value = workspace;
            const name = (id) => (all.find((w) => w.assistant_id === id) || { name: 'A deleted workflow' }).name;
            body.replaceChildren(
                h('div', { class: 'workflows-head' },
                    h('div', {}, h('h3', {}, 'Workflows'), h('p', { class: 'connections-hint' }, 'Steps that the AI does one after the other: ask a model, look in documents, ask a system. A workflow reads what the person who runs it may read, and changes nothing.')),
                    h('div', { class: 'connections-buttons' }, places.length > 1 && where, button('New workflow', () => edit({ name: '', about: '', workflow: EMPTY, mine: true }), 'primary'))),
                all.length ? h('ul', { class: 'workflows-cards' }, all.map(tile)) : h('div', { class: 'workflows-none' }, h('strong', {}, 'No workflow yet'), h('p', {}, 'Begin with one of these, or with an empty one.')),
                h('h4', {}, 'Ready to begin with'),
                h('ul', { class: 'workflows-cards' }, READY.map((r) => h('li', {}, h('button', { type: 'button', class: 'workflows-card', click: () => edit({ ...r, mine: true }) }, marks(r.workflow.steps), h('strong', {}, r.name), h('span', {}, r.about))))),
                h('h4', {}, 'Your last runs'),
                runs.data.runs.length ? h('ul', { class: 'connections-list' }, runs.data.runs.map((r) => h('li', { class: 'connections-row' },
                    h('span', {}, h('span', { class: `workflows-state is-${r.state}` }, STATES[r.state]), ' ', name(r.assistant_id), h('small', {}, `${when(r.begun_at)}${r.why && r.state === 'failed' ? ` · ${r.why}` : ''}`)),
                    button('Look', () => openRun(r.run_id, null))))) : h('p', { class: 'connections-hint' }, 'None yet. Only you see your runs.'));
            return say('');
        }

        /** Small icons of its steps. */
        const marks = (steps) => {
            const kinds = [];
            WorkflowOutline.walk(steps, (s) => kinds.push(s.kind));
            return h('span', { class: 'workflows-marks workflow-kinds', 'aria-hidden': 'true' }, kinds.slice(0, 6).map((k) => h('span', { 'data-kind': k, class: 'workflow-mark' }, WorkflowCanvas.icon(k))));
        };

        function tile(w) {
            const state = w.latest > w.version && w.mine ? `Version ${w.version} runs, version ${w.latest} isn't published` : `Version ${w.version}`;
            return h('li', {}, h('div', { class: 'workflows-card' },
                h('strong', {}, w.name), h('span', {}, w.about || 'No description'),
                h('small', {}, [state, w.mine ? (w.shared === 'workspace' ? 'Shared in the workspace' : 'Only for you') : `From ${w.owner_name || 'a colleague'}`].join(' · ')),
                h('span', { class: 'connections-buttons' }, button('Run', () => open(w.assistant_id, true), 'primary'), button(w.mine ? 'Change' : 'Look', () => open(w.assistant_id)))));
        }

        async function open(id, run = false) {
            say('');
            const one = await call('GET', `/workflows/${id}`);
            if (!one.ok) return say(failure(one), true);
            if (run) return begin(one.data, one.data.version);
            if (one.data.mine && one.data.latest > one.data.version) {
                const last = await call('GET', `/workflows/${id}?version=${one.data.latest}`);
                if (last.ok) return edit(last.data);
            }
            return edit(one.data);
        }

        // ---------------------------------------------------------------------
        // The picture, and the settings beside it
        // ---------------------------------------------------------------------
        async function edit(one) {
            stopLooking();
            say('');
            if (!assistants.length) call('GET', '/assistants').then((r) => { if (r.ok) assistants = r.data.assistants; });
            if (!models.length) ask('GET', '/v1/models', undefined, workspace).then((r) => { if (r.ok) models = r.data.data.map((m) => m.id); });
            const id = one.assistant_id;
            const history = new WorkflowOutline.History({ name: one.name, about: one.about || '', workflow: one.workflow });
            let saved = id ? history.now : null;
            let latest = one.latest || 0;
            let inUse = one.in_use || 0;
            let made = id;
            let shared = one.shared || 'private';
            let selected = null;
            let wrong = {};
            let checking = null;
            const mine = one.mine;
            const flow = () => history.now.workflow;
            const fieldsOf = (step) => (step.kind === 'documents' ? ['name', 'page', 'heading', 'text'] : ((known.systems.find((s) => s.capability === step.capability) || {}).returns || []));

            const side = h('aside', { class: 'workflow-side', 'aria-label': 'Settings' });
            const title = h('input', { class: 'workflow-name', type: 'text', maxlength: 80, placeholder: 'Name of the workflow', 'aria-label': 'Name of the workflow', value: one.name, ...(!mine && { readonly: '' }) });
            title.addEventListener('input', () => { history.put({ ...history.now, name: title.value }, 'name'); show(); });
            const state = h('span', { class: 'workflow-version' });
            const save = button('Save', () => keep(), '');
            const attempt = button('Try it', () => tryIt());
            const publish = button('Publish', () => publishIt(), 'primary');
            const undo = tool('Undo (Ctrl+Z)', '↶', () => back('undo'));
            const redo = tool('Redo (Ctrl+Shift+Z)', '↷', () => back('redo'));
            const canvas = WorkflowCanvas.make({
                select: (step) => { if (step !== selected) { selected = step; draw(); settings(); } },
                open: (step) => { selected = step; draw(); settings(); const first = side.querySelector('textarea, input, select'); if (first) first.focus(); },
                add: (place, sign) => offer(place, sign),
                move: (step, place) => change(WorkflowOutline.move(flow(), step, place)),
                start: () => { selected = 'start'; draw(); settings(); },
                command,
            });
            const size = h('span', { class: 'workflow-size' });
            canvas.onZoom((z) => { size.textContent = `${Math.round(z * 100)}%`; });
            const box = h('div', { class: 'workflow-editor', keydown: keys },
                h('header', { class: 'workflow-bar' },
                    button('← All workflows', () => { if (leave()) list(); }), title, state,
                    h('span', { class: 'connections-buttons' }, mine && [save, attempt, publish], !mine && button('Run', () => begin(one, one.version), 'primary'))),
                h('div', { class: 'workflow-main' },
                    h('div', { class: 'workflow-stage' }, canvas.el,
                        h('div', { class: 'workflow-tools' }, tool('Smaller', '−', () => canvas.zoom(1 / 1.2)), size, tool('Larger', '+', () => canvas.zoom(1.2)), tool('Show everything', '⤢', canvas.fit), mine && [undo, redo],
                            tool('Whole window', '⛶', () => { box.classList.toggle('whole'); canvas.fit(); }))),
                    side));
            body.replaceChildren(box);

            function draw() {
                canvas.draw(flow(), { selected, wrong, locked: !mine, about: (s) => WorkflowStep.about(s, flow(), known.systems) });
            }
            const changed = () => !saved || !same(saved, history.now);
            function show() {
                state.textContent = !mine ? `Version ${one.version}` : changed() ? 'Not saved' : latest > inUse ? `Version ${latest}, not published` : `Version ${latest}, published`;
                state.classList.toggle('workflow-open', mine && (changed() || latest > inUse));
                save.disabled = !changed();
                publish.disabled = !changed() && latest === inUse;
                undo.disabled = !history.before.length;
                redo.disabled = !history.after.length;
            }
            /** Another workflow. again: the settings beside it are made again too. */
            function change(next, what = '', again = true) {
                history.put({ ...history.now, workflow: next }, what);
                if (selected && selected !== 'start' && !WorkflowOutline.find(next, selected)) selected = null;
                draw();
                show();
                if (again) settings();
                check();
            }
            function back(way) {
                history[way]();
                title.value = history.now.name;
                change(flow());
            }
            /** What the server says about it, a moment after the last change. */
            function check() {
                clearTimeout(checking);
                checking = setTimeout(async () => {
                    const asked = flow();
                    const r = asked.steps.length ? await call('POST', '/workflows/check', { workflow: asked }) : { ok: true, data: { right: true } };
                    if (!r.ok || asked !== flow() || !box.isConnected) return;
                    wrong = r.data.right || !r.data.step ? {} : { [r.data.step]: words(r.data.message) };
                    draw();
                    const note = side.querySelector('.workflow-wrong');
                    if (note) { note.textContent = wrong[selected] || ''; }
                }, CHECK_AFTER);
            }
            const words = (message) => message.replace(/^step '[^']*': /, '').replace(/^./, (c) => c.toUpperCase());

            // ---- The settings of what is chosen ----------------------------------
            function settings() {
                if (selected === 'start') {
                    side.replaceChildren(heading('start', 'Start', 'What the workflow asks for'), ...(mine ? [WorkflowStep.start(flow(), { change })] : []));
                    return;
                }
                const at = selected && WorkflowOutline.find(flow(), selected);
                if (!at) { side.replaceChildren(...general()); return; }
                const { step, place } = at;
                const kind = kindOf(step.kind);
                const values = WorkflowOutline.values(flow(), step.id, fieldsOf);
                const form = WorkflowStep.form(step, {
                    kind, systems: known.systems, assistants, models, values,
                    change: (next, what, again) => change(WorkflowOutline.change(flow(), next), `${step.id} ${what}`, again),
                });
                if (!mine) for (const input of form.querySelectorAll('input, select, textarea')) input.disabled = true;
                side.replaceChildren(heading(step.kind, kind ? kind.title : step.kind, kind ? kind.about : ''),
                    h('p', { class: 'workflow-wrong', role: 'status' }, wrong[step.id] || ''), form,
                    ...(mine ? [h('div', { class: 'workflow-step-buttons' },
                        button('Add a step after it', (e) => offer({ ...place, at: place.at + 1 }, e.target)),
                        WorkflowOutline.holds(step).map((key) => button({ steps: step.kind === 'if' ? 'Add to “yes”' : 'Add inside', otherwise: 'Add to “no”' }[key] || 'Add inside', (e) => offer({ parent: step.id, key, at: (step[key] || []).length }, e.target))),
                        button('Copy', () => command('copy', step.id)), button('Delete', () => command('delete', step.id)))] : []));
            }
            const heading = (kind, name, about) => h('div', { class: 'workflow-heading workflow-kinds' }, h('span', { 'data-kind': kind, class: 'workflow-mark' }, WorkflowCanvas.icon(kind)), h('div', {}, h('h4', {}, name), h('small', {}, about)));

            function general() {
                const about = h('textarea', { rows: 3, maxlength: 300, 'aria-label': 'What it is for', placeholder: 'What it is for, in a sentence' });
                about.value = history.now.about;
                about.readOnly = !mine;
                about.addEventListener('input', () => { history.put({ ...history.now, about: about.value }, 'about'); show(); });
                const open = h('input', { type: 'checkbox', ...(shared === 'workspace' && { checked: '' }), ...(!mine && { disabled: '' }), change: () => share(open) });
                const parts = [h('h4', {}, 'This workflow'), about, h('label', { class: 'workflow-tick' }, open, 'Everybody in the workspace may run it')];
                if (mine && !flow().steps.length) parts.push(h('p', { class: 'workflow-quiet' }, 'Press + in the picture to add the first step.'));
                else parts.push(h('p', { class: 'workflow-quiet' }, mine ? 'Choose a step to change it. Drag one to another +, or move it with Alt and the arrows.' : 'Choose a step to see what it does.'));
                if (mine && made) parts.push(versions(), h('div', { class: 'workflow-step-buttons' }, button('Delete this workflow', (e) => sure(e.target))));
                return parts;
            }
            async function share(tick) {
                const next = tick.checked ? 'workspace' : 'private';
                if (made) {
                    const r = await call('PUT', `/assistants/${made}/sharing`, { shared: next });
                    if (!r.ok) { tick.checked = !tick.checked; return say(failure(r), true); }
                }
                shared = next;
                return say(next === 'workspace' ? 'Everybody in the workspace may run it once it is published.' : 'Only you may run it.');
            }
            function versions() {
                const inside = h('ul', { class: 'workflow-versions' });
                const more = h('details', {}, h('summary', {}, 'Earlier versions'), inside);
                more.addEventListener('toggle', async () => {
                    if (!more.open) return;
                    const r = await call('GET', `/assistants/${made}/versions`);
                    if (!r.ok) { inside.replaceChildren(h('li', {}, failure(r))); return; }
                    inside.replaceChildren(...r.data.versions.map((v) => h('li', {}, h('span', {}, `Version ${v.version}${v.version === inUse ? ', published' : ''}`, h('small', {}, when(v.made_at))),
                        v.version !== inUse && button('Publish', async () => { const p = await call('POST', `/workflows/${made}/publish`, { version: v.version }); if (!p.ok) { say(failure(p), true); return; } inUse = v.version; show(); settings(); say(`Version ${v.version} runs from now on.`); }))));
                });
                return more;
            }
            function sure(pressed) {
                pressed.replaceWith(h('span', { class: 'connections-buttons' }, 'With all its versions and runs?', button('Delete', async () => {
                    const r = await call('DELETE', `/assistants/${made}`);
                    if (!r.ok) return say(failure(r), true);
                    return list();
                }, 'danger'), button('Keep it', () => settings())));
            }

            // ---- Adding, and what the keyboard does -------------------------------
            function offer(place, sign) {
                const old = box.querySelector('.workflow-menu');
                if (old) old.close();
                const close = () => { menu.remove(); sign.classList.remove('open'); window.removeEventListener('pointerdown', outside, true); };
                const outside = (e) => { if (!menu.contains(e.target)) close(); };
                const menu = h('div', {
                    class: 'workflow-menu workflow-kinds', role: 'dialog', 'aria-label': 'Which step?', keydown: (e) => {
                        const all = [...menu.querySelectorAll('button')];
                        const way = { ArrowDown: 1, ArrowUp: -1 }[e.key];
                        if (e.key === 'Escape') { close(); sign.focus(); } else if (way) all[(all.indexOf(document.activeElement) + way + all.length) % all.length].focus();
                        else return;
                        e.preventDefault();
                        e.stopPropagation();
                    },
                }, known.kinds.map((k) => h('button', { type: 'button', click: () => { close(); insert(place, k); } },
                    h('span', { 'data-kind': k.kind, class: 'workflow-mark' }, WorkflowCanvas.icon(k.kind)), h('span', { class: 'workflow-words' }, h('strong', {}, k.title), h('span', {}, k.about)))));
                menu.close = close;
                box.append(menu);
                sign.classList.add('open');
                const [s, b] = [sign.getBoundingClientRect(), box.getBoundingClientRect()];
                menu.style.left = `${Math.max(8, Math.min(s.left - b.left - 20, b.width - menu.offsetWidth - 8))}px`;
                menu.style.top = `${Math.max(8, Math.min(s.bottom - b.top + 8, b.height - menu.offsetHeight - 8))}px`;
                window.addEventListener('pointerdown', outside, true);
                menu.querySelector('button').focus();
            }
            function insert(place, kind) {
                const step = { id: WorkflowOutline.freeId(WorkflowOutline.ids(flow()), IDS[kind.kind] || kind.kind), kind: kind.kind, v: kind.v, title: kind.title };
                for (const key of kind.holds) step[key] = [];
                // What is most likely meant: the list, or the value, that came last.
                const next = WorkflowOutline.add(flow(), place, step);
                const values = WorkflowOutline.values(next, step.id, fieldsOf);
                const list = values.filter((v) => v.list).at(-1);
                if (step.kind === 'for_each' && list) step.list = `{{${list.path}}}`;
                if (step.kind === 'if') Object.assign(step, { is: 'more', than: '0' }, list && { value: `{{${list.path}.count}}` });
                selected = step.id;
                change(WorkflowOutline.add(flow(), place, step));
                canvas.focus(step.id);
            }
            let copied = null;
            function command(name, id) {
                const at = id && WorkflowOutline.find(flow(), id);
                if (name === 'paste' && copied) {
                    const place = at ? { ...at.place, at: at.place.at + 1 } : { parent: null, key: 'steps', at: flow().steps.length };
                    const twin = WorkflowOutline.twin(flow(), copied);
                    selected = twin.id;
                    change(WorkflowOutline.add(flow(), place, twin));
                    canvas.focus(twin.id);
                }
                if (!at || !mine) return;
                if (name === 'copy') { copied = at.step; say('Copied. Choose a step and press Ctrl+V to put it after that one.'); }
                if (name === 'delete') { change(WorkflowOutline.remove(flow(), id)); say(`“${at.step.title}” is deleted. Ctrl+Z brings it back.`); }
                if (name === 'add') offer({ ...at.place, at: at.place.at + 1 }, box.querySelector(`[data-step="${CSS.escape(id)}"]`));
                if (name === 'earlier' || name === 'later') {
                    const to = at.place.at + (name === 'later' ? 2 : -1);
                    const beside = at.place.parent === null ? flow().steps : WorkflowOutline.find(flow(), at.place.parent).step[at.place.key];
                    if (to >= 0 && to <= beside.length) { change(WorkflowOutline.move(flow(), id, { ...at.place, at: to })); canvas.focus(id); }
                }
            }
            function keys(e) {
                if (!mine || !(e.ctrlKey || e.metaKey)) return;
                const key = e.key.toLowerCase();
                // In a text box, these belong to the text.
                const typing = e.target.closest('input, textarea');
                if (key === 's') keep();
                else if (typing) return;
                else if (key === 'z') back(e.shiftKey ? 'redo' : 'undo');
                else if (key === 'y') back('redo');
                else if (key === 'c' && !String(getSelection())) command('copy', selected);
                else if (key === 'v') command('paste', selected);
                else return;
                e.preventDefault();
            }

            // ---- Save, try, publish ----------------------------------------------
            async function keep() {
                if (!changed()) return true;
                const now = history.now;
                if (!now.name.trim()) { title.focus(); say('Give the workflow a name first.', true); return false; }
                if (!now.workflow.steps.length) { say('Add a step first.', true); return false; }
                const sent = { name: now.name, about: now.about, workflow: now.workflow };
                const r = made ? await call('PUT', `/workflows/${made}`, { ...sent, version: latest }) : await call('POST', '/workflows', { ...sent, shared });
                if (!r.ok) { say(`Not saved. ${words(failure(r))}`, true); check(); return false; }
                // The first version is in use at once: there was none before it.
                [made, latest, saved] = [r.data.assistant_id, r.data.version, now];
                inUse = r.data.in_use || inUse || 1;
                show();
                if (!selected) settings();
                say(latest > inUse ? 'Saved. Try it, and publish it when it is right.' : 'Saved.');
                return true;
            }
            async function tryIt() {
                if (!await keep()) return;
                begin({ assistant_id: made, name: history.now.name, workflow: flow() }, latest);
            }
            async function publishIt() {
                if (!await keep()) return;
                if (latest > inUse) {
                    const r = await call('POST', `/workflows/${made}/publish`, { version: latest });
                    if (!r.ok) { say(failure(r), true); return; }
                    inUse = latest;
                }
                show();
                settings();
                say(`Version ${latest} runs from now on. Runs that have begun keep theirs.`);
            }

            leave = () => !mine || !changed() || (!saved && !flow().steps.length) || window.confirm('Leave without saving your changes?');
            draw();
            show();
            settings();
            if (mine && id) check();
        }

        // ---------------------------------------------------------------------
        // Running one
        // ---------------------------------------------------------------------
        async function begin(one, version) {
            say('');
            const asks = one.workflow.asks || [];
            const send = async (input) => {
                const r = await call('POST', `/workflows/${one.assistant_id}/runs`, { input, version });
                if (!r.ok) return say(failure(r), true);
                leave = () => true;
                return openRun(r.data.run_id, one);
            };
            if (!asks.length) return send({});
            const inputs = asks.map((a) => h('textarea', { rows: 2, ...(a.needed && { required: '' }), 'aria-label': a.label }));
            const dialog = h('dialog', { class: 'workflow-dialog', close: () => dialog.remove() }, h('form', { method: 'dialog', submit: () => send(Object.fromEntries(asks.map((a, n) => [a.name, inputs[n].value]))) },
                h('h3', {}, one.name), asks.map((a, n) => h('label', {}, h('span', {}, a.label, !a.needed && ' (if you like)'), inputs[n])),
                h('div', { class: 'connections-buttons' }, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Run'), button('Cancel', () => dialog.close()))));
            el.append(dialog);
            dialog.showModal();
            return undefined;
        }

        async function openRun(runId, from) {
            stopLooking();
            const first = await call('GET', `/workflow-runs/${runId}`);
            if (!first.ok) return say(failure(first), true);
            let run = first.data;
            let one = from;
            if (!one) {
                const r = await call('GET', `/workflows/${run.assistant_id}?version=${run.version}`);
                if (!r.ok) return say(`This version of the workflow can't be read: ${failure(r)}`, true);
                one = r.data;
            }
            leave = () => true;
            let selected = null;
            const state = h('span', { class: 'workflows-state' });
            const side = h('aside', { class: 'workflow-side', 'aria-label': 'What came out' });
            const stop = button('Stop', async () => { const r = await call('POST', `/workflow-runs/${runId}/stop`, {}); if (!r.ok) say(failure(r), true); look(); });
            const canvas = WorkflowCanvas.make({ select: (id) => { selected = id; draw(); results(); }, open: () => {}, add: () => {}, move: () => {}, start: () => { selected = 'start'; draw(); results(); }, command: () => {} });
            const again = button('Run again', () => begin(one, run.version));
            body.replaceChildren(h('div', { class: 'workflow-editor' },
                h('header', { class: 'workflow-bar' }, button('← All workflows', list), h('strong', { class: 'workflow-name' }, one.name), state,
                    h('span', { class: 'connections-buttons' }, stop, again, button('Open the workflow', () => open(run.assistant_id)))),
                h('div', { class: 'workflow-main' }, h('div', { class: 'workflow-stage' }, canvas.el, h('div', { class: 'workflow-tools' }, tool('Smaller', '−', () => canvas.zoom(1 / 1.2)), tool('Larger', '+', () => canvas.zoom(1.2)), tool('Show everything', '⤢', canvas.fit))), side)));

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
                            s.state === 'failed' ? h('p', { class: 'failed' }, s.why) : s.state === 'done' ? WorkflowStep.result(s.result) : h('p', { class: 'workflow-quiet' }, s.why ? `At work: ${s.why}` : 'At work …')))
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
                stopLooking();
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

        window.addEventListener('beforeunload', (e) => { if (body.querySelector('.workflow-open') && body.querySelector('.workflow-version').textContent === 'Not saved') e.preventDefault(); });
        return Object.assign(el, { refresh });
    }

    const api = { READY, panel, statesOf };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.WorkflowsAdmin = api;
}(typeof window === 'undefined' ? this : window));
