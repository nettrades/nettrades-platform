// =============================================================================
// FILE: launcher/workflow-editor.js
// PURPOSE:
//   Building a workflow (#977): the bar with Save, Try it and Publish, the
//   picture (workflow-canvas.js), and the settings of the chosen step beside it
//   (workflow-step.js). workflows-admin.js opens it:
//
//     WorkflowEditor.open(app, workflow)
//
//   app is what the parts of the page share; workflows-admin.js describes it.
//
//   EVERY CHANGE goes through change(): a new workflow (workflow-outline.js) is
//   put into the history, drawn, and checked by the server a moment later. What
//   is wrong is marked on its card.
//
//   SAVED, TRIED, PUBLISHED. Saving makes a new version that only its owner can
//   run. Publishing says that this version runs when somebody begins it.
//
//   The image of the web pages holds a copy of this file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, ModelsAdmin, WorkflowCanvas, WorkflowOutline, WorkflowStep */
/* exported WorkflowEditor */

(function (root) {
    'use strict';

    const { button, failure } = ModelsAdmin;
    const CHECK_AFTER = 500; // after the last change
    // What a new step is called in the references of later steps.
    const IDS = { ask: 'answer', documents: 'passages', system: 'entries', if: 'choice', for_each: 'each' };
    // What somebody was working on. The Launcher makes its panels again when another
    // one is opened, and the list then offers to go on. In memory only.
    let atWork = null;

    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

    /** Opens this workflow in the panel. Without an assistant_id it is a new one. */
    function open(app, one) {
        const { body, call, list, say, tool, known } = app;
        const kindOf = (name) => known.kinds.find((k) => k.kind === name);
        say('');
        const id = one.assistant_id;
        const history = new WorkflowOutline.History({ name: one.name, about: one.about || '', workflow: one.workflow });
        let saved = one.saved !== undefined ? one.saved : id ? history.now : null;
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
        const save = button('Save', () => keep());
        const attempt = button('Try it', () => tryIt());
        const publish = button('Publish', () => publishIt(), 'primary');
        const undo = tool('Undo (Ctrl+Z)', 'undo', () => back('undo'));
        const redo = tool('Redo (Ctrl+Shift+Z)', 'redo', () => back('redo'));
        const canvas = WorkflowCanvas.make({
            select: (step) => { if (step !== selected) { selected = step; draw(); settings(); } },
            open: (step) => { selected = step; draw(); settings(); const first = side.querySelector('textarea, input, select'); if (first) first.focus(); },
            add: (place, sign) => offer(place, sign),
            move: (step, place) => change(WorkflowOutline.move(flow(), step, place)),
            start: () => { selected = 'start'; draw(); settings(); },
            command,
        });
        const size = h('span', { class: 'workflow-size', title: 'Ctrl and the wheel of the mouse change it too' });
        canvas.onZoom((z) => { size.textContent = `${Math.round(z * 100)}%`; });
        const box = h('div', { class: 'workflow-editor', keydown: keys },
            h('header', { class: 'workflow-bar' },
                button('← All workflows', () => { if (app.leave()) list(); }), title, state,
                h('span', { class: 'connections-buttons' }, mine && [save, attempt, publish], !mine && button('Run', () => app.begin(one, one.version), 'primary'))),
            h('div', { class: 'workflow-main' },
                h('div', { class: 'workflow-stage' }, canvas.el, app.says,
                    h('div', { class: 'workflow-tools' }, tool('Smaller', 'smaller', () => canvas.zoom(1 / 1.2)), size, tool('Larger', 'larger', () => canvas.zoom(1.2)), tool('Show everything', 'fit', canvas.fit), mine && [undo, redo],
                        tool('Whole window', 'whole', () => { box.classList.toggle('whole'); canvas.fit(); }))),
                side));
        body.replaceChildren(box);

        function draw() {
            canvas.draw(flow(), { selected, wrong, locked: !mine, about: (s) => WorkflowStep.about(s, flow(), known.systems) });
        }
        const changed = () => (saved ? !same(saved, history.now) : flow().steps.length > 0);
        function show() {
            state.textContent = !mine ? `Version ${one.version}` : changed() ? 'Not saved' : !latest ? 'New' : latest > inUse ? `Version ${latest}, not published` : `Version ${latest}, published`;
            state.classList.toggle('workflow-open', mine && (changed() || latest > inUse));
            save.disabled = !changed();
            publish.disabled = !changed() && latest === inUse;
            undo.disabled = !history.before.length;
            redo.disabled = !history.after.length;
            const now = history.now;
            atWork = mine && changed() ? { ...one, ...now, assistant_id: made, latest, in_use: inUse, shared, saved } : null;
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
                kind, systems: known.systems, assistants: app.assistants, models: app.models, values,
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
            else parts.push(h('p', { class: 'workflow-quiet' }, mine ? 'Choose a step to change it. Drag a step to another + to move it. Drag the background to look around; Ctrl and the wheel of the mouse zoom.' : 'Choose a step to see what it does.'));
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
                inside.replaceChildren(...r.data.versions.map((v) => h('li', {}, h('span', {}, `Version ${v.version}${v.version === inUse ? ', published' : ''}`, h('small', {}, app.when(v.made_at))),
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
            app.begin({ assistant_id: made, name: history.now.name, workflow: flow() }, latest);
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

        app.leave = () => {
            if (atWork && !window.confirm('Leave without saving your changes?')) return false;
            forget();
            return true;
        };
        draw();
        show();
        settings();
        if (mine && id) check();
    }

    const unsaved = () => atWork;
    function forget() { atWork = null; }

    const api = { forget, open, unsaved };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.WorkflowEditor = api;
}(typeof window === 'undefined' ? this : window));
