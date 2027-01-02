// =============================================================================
// FILE: launcher/nodes-admin.js
// PURPOSE:
//   The organisation's rules for its NODEs (#616, #310, #184;
//   src/core/node_policy.py): which models people may run on their computers,
//   where the computers get models, whether a model may look into people's
//   folders (#645), which programs with tools they may add (#646), which
//   formats they answer in, and what happens to one that can't reach the
//   Coordinator. And which of the computers answer questions of other people
//   (#611, src/core/node_work.py), and which model each of those keeps ready with
//   nobody at it (#939). In the Launcher under Organisation and in the
//   Coordinator's admin console; the image of the web pages holds a copy of this
//   file, nodes-admin.css and dom.js.
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. known() gives our catalogue, to choose models from:
//   [{ name, quant, sha256 }]. A model is known by the SHA-256 of its file,
//   so the screen shows a name and sends both.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const CHOICES = [
        ['any', 'Any model', 'People choose the models on their computers themselves.'],
        ['listed', 'Only these', 'People choose among the models that you tick.'],
        ['fixed', 'Only this one', 'Every computer uses the same model.'],
    ];
    const SOURCES = [
        ['internet', 'The internet', 'Our catalogue, the search on Hugging Face, and addresses that people type.'],
        ['catalogue', 'Our catalogue', 'Models that NETTRADES has checked, each with a fixed SHA-256.'],
        ['cache', 'This Coordinator only', 'Nothing comes from the internet.'],
    ];
    const FORMATS = [
        ['chat_completions', 'OpenAI Chat Completions'],
        ['responses', 'OpenAI Responses'],
        ['messages', 'Anthropic Messages'],
    ];
    const DIGEST = /^[0-9a-f]{64}$/;

    /** Why it was not done, for a person. */
    function failure(r) {
        const why = (r.data && r.data.detail) || r.error;
        if (typeof why === 'string') return why;
        if (why && why.error) return why.error;
        return Array.isArray(why) && why[0] ? why[0].msg : 'the Coordinator gave no answer';
    }

    const nameOf = (m) => (m.quant ? `${m.name} (${m.quant})` : m.name);

    /** What there is to tick: our catalogue, and what the rule names besides. Each file once. */
    function offered(catalogue, models) {
        const all = new Map();
        for (const m of catalogue) if (m.sha256) all.set(m.sha256, { name: nameOf(m), sha256: m.sha256 });
        for (const m of models) all.set(m.sha256, m); // the name that the administrator gave counts
        return [...all.values()];
    }

    /** What is wrong with a rule, in words; nothing when it can be saved. */
    function wrongWith({ choice, models }) {
        if (choice === 'fixed' && models.length !== 1) return 'Choose the one model that every computer uses.';
        return '';
    }

    /** One program as a text, to compare and to show: quotes where a part has a space. */
    const commandOf = ({ command, args }) => [command, ...args].map((w) => (/[\s"']/.test(w) || !w ? `"${w}"` : w)).join(' ');

    /** What a change means for the people, before it is saved: only what takes something away. */
    function consequences(before, after) {
        const said = [];
        const own = after.own_models;
        if (own.choice !== 'any' && JSON.stringify(own) !== JSON.stringify(before.own_models)) {
            said.push(own.models.length ? 'A model that is not chosen here stops within a minute, also in the middle of an answer. Its file stays on the computer.'
                : 'No model is chosen, so no computer answers with a model of its own any more.');
        }
        if (before.agent_changes && !after.agent_changes) said.push('Models can\'t change files on these computers any more.');
        if (before.agent_tools && !after.agent_tools) said.push('Models stop looking into folders on these computers.');
        const gone = before.agent_servers.filter((p) => !after.agent_servers.some((q) => JSON.stringify(q) === JSON.stringify(p)));
        if (gone.length) said.push(`Models can't use ${gone.map((p) => `“${commandOf(p)}”`).join(', ')} any more. A program that runs is stopped within a minute.`);
        const off = FORMATS.filter(([key]) => before.api_formats[key] && !after.api_formats[key]).map(([, name]) => name);
        if (off.length) said.push(`Programs that use ${off.join(' or ')} on these computers get no answer any more.`);
        return said;
    }

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);

    /** What the computers that answer have now, from GET /inference/engines. */
    function readyNow(engines) {
        const c = (engines || []).find((e) => e.kind === 'computers');
        if (!c || !c.places) return 'None is ready now. A computer is ready when its person has a model of this Coordinator loaded and doesn\'t use it.';
        return `${c.places === 1 ? 'One is' : `${c.places} are`} ready or answering now, with ${c.models.join(', ')}.`;
    }

    // How it stands with the model that a computer keeps ready
    // (nettrades-node/internal/standby).
    const STANDBY = {
        ready: 'ready', loading: 'loading the model', downloading: 'getting the model', other: 'its person has loaded another model',
        waiting: 'waits, because its person needs the computer or stopped a model a short time ago',
        no_room: 'not enough free memory for the model', failed: 'the model couldn\'t be loaded; its log says why',
    };

    /** What is said below a computer's name. */
    function stateOf(n) {
        if (!n.is_healthy) return 'Offline';
        return n.answers && n.keeps_model ? `Online: ${STANDBY[n.standby] || 'it hasn\'t said yet whether the model is ready'}` : 'Online';
    }

    /** The models that one computer alone keeps ready: nobody takes its place. */
    function alone(nodes, models) {
        const ready = nodes.filter((n) => n.is_healthy && n.answers && n.keeps_model && n.standby === 'ready');
        return models.filter((m) => ready.filter((n) => n.keeps_model === m.sha256).length === 1).map((m) => m.name);
    }

    /** The computers, each with a switch: whether it answers for other people. */
    function answering(call) {
        const list = h('ul', { class: 'nodes-models' });
        const [ready, second] = [h('p', { class: 'nodes-hint' }), h('p', { class: 'nodes-hint' })];
        const asking = h('div', {});
        const status = h('p', { class: 'nodes-status', role: 'status' });
        const say = (text, bad = false) => { status.className = `nodes-status${bad ? ' failed' : ''}`; status.textContent = text; };

        async function set(node, on, box) {
            asking.replaceChildren();
            box.disabled = true;
            const r = await call('PUT', `/nodes/${node.node_id}/answers`, { on });
            box.disabled = false;
            box.checked = r.ok ? on : !on;
            if (r.ok) await refresh(); // what it keeps ready can be chosen now, or not any more
            if (!r.ok) return say(`Not changed: ${failure(r)}`, true);
            return say(on ? `${node.hostname || node.node_id} answers for other people, when nobody uses its model.` : `${node.hostname || node.node_id} doesn't answer for other people any more. An answer that it was writing has ended.`);
        }
        /** Turning it on is asked first: it says who could read the questions. */
        function wanted(node, box) {
            say('');
            if (!box.checked) return set(node, false, box);
            box.checked = false;
            const no = button('Cancel', () => { asking.replaceChildren(); box.focus(); });
            asking.replaceChildren(h('div', { class: 'nodes-question', role: 'group', 'aria-label': 'Before it is turned on' },
                h('p', {}, `${node.hostname || node.node_id} will get questions of other people in your organisation, with the text and pictures in them. Whoever manages that computer could read them.`),
                h('div', { class: 'nodes-buttons' }, button('Turn it on', () => set(node, true, box), 'primary'), no)));
            return no.focus();
        }
        /** The model that a computer keeps ready; nothing to choose while it answers nobody. */
        function keeps(n, models) {
            if (!n.answers) return null;
            const named = models.some((m) => m.sha256 === n.keeps_model) || !n.keeps_model ? [] : [{ sha256: n.keeps_model, name: 'A model that is no longer offered' }];
            const pick = h('select', { name: 'keeps', 'aria-label': `The model that ${n.hostname || n.node_id} keeps ready`, change: () => keep(n, pick) },
                h('option', { value: '' }, 'Only what its person loads'),
                [...models, ...named].map((m) => h('option', { value: m.sha256 }, `Keeps ready: ${m.name}`)));
            pick.value = n.keeps_model || '';
            return pick;
        }
        async function keep(n, pick) {
            pick.disabled = true;
            const r = await call('PUT', `/nodes/${n.node_id}/answers`, { on: true, model: pick.value || null });
            const text = pick.selectedOptions[0].textContent;
            await refresh();
            if (!r.ok) return say(`Not changed: ${failure(r)}`, true);
            return say(r.ok && pick.value ? `${n.hostname || n.node_id}: ${text}. It gets the file from this Coordinator if it has none, and loads it when nobody uses the computer's model.`
                : `${n.hostname || n.node_id} loads no model by itself.`);
        }
        function draw(nodes, models) {
            const own = nodes.filter((n) => typeof n.answers === 'boolean' && /^nd-[0-9a-f]{16}$/.test(n.node_id));
            list.replaceChildren(...(own.length ? own.map((n) => {
                const box = h('input', { type: 'checkbox', name: 'answers', value: n.node_id, checked: n.answers, change: () => wanted(n, box) });
                return h('li', {}, h('label', { class: 'nodes-tick' }, box, h('span', {}, n.hostname || n.node_id, h('small', {}, stateOf(n)))), keeps(n, models));
            }) : [h('li', { class: 'nodes-hint' }, 'No computer has joined yet.')]));
            const single = alone(own, models);
            second.textContent = single.length ? `Only one computer keeps ${single.join(', ')} ready. Choose the same model for a second one, and it takes over when the first is switched off.` : '';
        }
        async function refresh() {
            say(''); asking.replaceChildren();
            const [r, e] = await Promise.all([call('GET', '/nodes'), call('GET', '/inference/engines')]);
            if (!r.ok) { list.replaceChildren(); ready.textContent = second.textContent = ''; return say(failure(r), true); }
            ready.textContent = e.ok ? readyNow(e.data.engines) : '';
            return draw(r.data.nodes, r.data.models || []);
        }
        const box = h('section', { class: 'nodes-answering' },
            h('h4', {}, 'Computers that answer for other people'),
            h('p', { class: 'nodes-hint' }, 'A computer whose model is loaded can answer questions of your whole organisation: one at a time while somebody is at it, up to four at the same time when nobody is. Its own person comes first, and can refuse. People choose the model by its name, as every other one.'),
            h('p', { class: 'nodes-hint' }, 'For a spare computer, choose the model that it keeps ready. It then loads that one by itself, also after a restart.'),
            ready, second, list, asking, status);
        box.refresh = refresh;
        return box;
    }

    function panel({ call, known = async () => [] }) {
        const others = answering(call);
        const status = h('p', { class: 'nodes-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `nodes-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const inside = h('div', { class: 'nodes-inside' });
        let id = 0;

        /** One of a few, below each other: [value, name, what it means]. */
        function choice(name, title, options, value, changed = () => {}) {
            return h('fieldset', { name }, h('legend', {}, title), options.map(([v, words, about]) => h('label', { class: 'nodes-tick' },
                h('input', { type: 'radio', name, value: v, checked: v === value, change: changed }), h('span', {}, words, h('small', {}, about)))));
        }

        function draw(saved, catalogue) {
            const listed = saved.own_models.models;
            let models = offered(catalogue, listed);
            const ticked = new Set(listed.map((m) => m.sha256));
            const form = h('form', { class: 'nodes-form', submit: (e) => { e.preventDefault(); save(); } });
            const chosen = (name) => form.querySelector(`input[name=${name}]:checked`).value;

            // ── The models ──
            const list = h('ul', { class: 'nodes-models' });
            const pick = h('div', { class: 'nodes-pick' }, list, another());
            function drawModels() {
                const rule = chosen('own_models');
                pick.hidden = rule === 'any';
                if (rule === 'fixed' && ticked.size > 1) ticked.clear();
                list.replaceChildren(...models.map((m) => h('li', {}, h('label', { class: 'nodes-tick' },
                    h('input', { type: rule === 'fixed' ? 'radio' : 'checkbox', name: 'model', value: m.sha256, checked: ticked.has(m.sha256), change: (e) => {
                        if (rule === 'fixed') ticked.clear();
                        if (e.target.checked) ticked.add(m.sha256); else ticked.delete(m.sha256);
                    } }), h('span', {}, m.name, h('small', { class: 'nodes-digest' }, `SHA-256 ${m.sha256}`))))));
            }
            /** A model that isn't in our catalogue. */
            function another() {
                const n = ++id;
                const name = h('input', { type: 'text', id: `nodes-name-${n}`, maxlength: 200, autocomplete: 'off', spellcheck: 'false' });
                const digest = h('input', { type: 'text', id: `nodes-digest-${n}`, maxlength: 64, autocomplete: 'off', spellcheck: 'false' });
                const add = () => {
                    const sha256 = digest.value.trim().toLowerCase();
                    if (!name.value.trim()) return say('Give the model a name.', true);
                    if (!DIGEST.test(sha256)) return say('A SHA-256 has 64 characters: 0 to 9 and a to f.', true);
                    models = offered(catalogue, [...models, { name: name.value.trim(), sha256 }]);
                    if (chosen('own_models') === 'fixed') ticked.clear();
                    ticked.add(sha256);
                    name.value = ''; digest.value = '';
                    drawModels();
                    return say('It is in the list. Save to use it.');
                };
                return h('details', {}, h('summary', {}, 'Another model'),
                    h('p', { class: 'nodes-hint' }, 'The site that a model comes from, such as Hugging Face, shows the SHA-256 of each file. The name is only for people to read.'),
                    h('div', { class: 'nodes-another' }, h('label', { for: name.id }, 'Name'), name, h('label', { for: digest.id }, 'SHA-256'), digest, button('Add', add)));
            }

            // ── The programs with tools ──
            let programs = saved.agent_servers;
            const allowed = h('ul', { class: 'nodes-models' });
            const drawPrograms = () => allowed.replaceChildren(...(programs.length ? programs.map((p) => h('li', { class: 'nodes-program' }, h('code', {}, commandOf(p)),
                button('Remove', () => { programs = programs.filter((q) => q !== p); drawPrograms(); say('Save to use it.'); }))) : [h('li', { class: 'nodes-hint' }, 'None. A model uses no other program.')]));
            /** The parts one by one: a NODE compares each of them. */
            function program() {
                const n = ++id;
                const command = h('input', { type: 'text', id: `nodes-command-${n}`, maxlength: 4096, autocomplete: 'off', spellcheck: 'false' });
                const args = h('textarea', { id: `nodes-args-${n}`, rows: 3, spellcheck: 'false' });
                const add = () => {
                    const p = { command: command.value.trim(), args: args.value.split('\n').map((a) => a.replace(/\r$/, '')).filter(Boolean) };
                    if (!p.command) return say('Give the command: a whole path, or the name of a program.', true);
                    if (programs.some((q) => JSON.stringify(q) === JSON.stringify(p))) return say('This one is in the list already.', true);
                    programs = [...programs, p];
                    command.value = ''; args.value = '';
                    drawPrograms();
                    return say('It is in the list. Save to use it.');
                };
                return h('details', {}, h('summary', {}, 'Allow a program'),
                    h('p', { class: 'nodes-hint' }, 'It counts only with exactly this command and these arguments, so choose an exact version where there is one. Every computer gets this list: no passwords here. People give those on their own computer.'),
                    h('div', { class: 'nodes-another' }, h('label', { for: command.id }, 'Command'), command, h('label', { for: args.id }, 'Arguments, one on each line'), args, button('Add', add)));
            }

            // ── The rest ──
            const minutes = h('input', { type: 'number', name: 'lapse', min: 1, max: 1440, required: true, value: Math.max(1, Math.round(saved.mode_lapse_seconds / 60)) });
            // A model that may not look into folders can't change files in them.
            const changes = h('input', { type: 'checkbox', name: 'agent_changes', checked: saved.agent_changes, disabled: !saved.agent_tools });
            const looks = h('input', { type: 'checkbox', name: 'agent_tools', checked: saved.agent_tools, change: () => { changes.disabled = !looks.checked; if (!looks.checked) changes.checked = false; } });
            const wanted = () => ({
                api_formats: Object.fromEntries(FORMATS.map(([key]) => [key, form.querySelector(`input[name=${key}]`).checked])),
                mode_lapse_seconds: minutes.value === minutes.defaultValue ? saved.mode_lapse_seconds : Number(minutes.value) * 60,
                model_source: chosen('model_source'),
                own_models: { choice: chosen('own_models'), models: chosen('own_models') === 'any' ? [] : models.filter((m) => ticked.has(m.sha256)) },
                agent_tools: looks.checked,
                agent_changes: looks.checked && changes.checked,
                agent_servers: programs,
            });
            const asking = h('div', {});
            const keep = button('Save', () => form.requestSubmit(), 'primary');
            async function send(body) {
                keep.disabled = true;
                const r = await call('PUT', '/node-policy', body);
                keep.disabled = false;
                asking.replaceChildren();
                if (!r.ok) return say(`Not saved: ${failure(r)}`, true);
                draw(r.data, catalogue);
                return say('Saved. Each computer follows it within a minute, or when it reaches the Coordinator again.');
            }
            function save() {
                const body = wanted();
                const wrong = wrongWith(body.own_models);
                if (wrong) return say(wrong, true);
                const same = ['api_formats', 'mode_lapse_seconds', 'model_source', 'own_models', 'agent_tools', 'agent_changes', 'agent_servers'].every((key) => JSON.stringify(body[key]) === JSON.stringify(saved[key]));
                if (same) return say('Nothing is different.');
                const means = consequences(saved, body);
                if (!means.length) return send(body);
                say('');
                const no = button('Cancel', () => { asking.replaceChildren(); keep.focus(); });
                asking.replaceChildren(h('div', { class: 'nodes-question', role: 'group', 'aria-label': 'Before it is saved' },
                    means.map((text) => h('p', {}, text)), h('div', { class: 'nodes-buttons' }, button('Save it', () => send(body), 'primary'), no)));
                return no.focus();
            }

            form.append(
                choice('own_models', 'Models that people may run', CHOICES, saved.own_models.choice, drawModels), pick,
                choice('model_source', 'Where the computers get models', SOURCES, saved.model_source),
                h('fieldset', { name: 'folders' }, h('legend', {}, 'People\'s files'),
                    h('label', { class: 'nodes-tick' }, looks,
                        h('span', {}, 'A model may look into folders', h('small', {}, 'People can choose folders on their computer that a model there may list, read and search. Nothing leaves the computer.'))),
                    h('label', { class: 'nodes-tick' }, changes,
                        h('span', {}, 'It may also change files, and asks first', h('small', {}, 'People can allow this for a folder. The Launcher then shows them each change to a text file, and it is made only when they say yes.')))),
                h('fieldset', { name: 'programs' }, h('legend', {}, 'Programs with tools'),
                    h('p', { class: 'nodes-hint' }, 'Programs that a model may use on people\'s computers (MCP servers). Each person adds one themselves, and approves it and its tools. It runs as that person.'),
                    allowed, program()),
                h('fieldset', { name: 'formats' }, h('legend', {}, 'Formats in which programs may ask'),
                    h('p', { class: 'nodes-hint' }, 'The computer\'s own models answer. Nothing is sent to OpenAI or Anthropic.'),
                    FORMATS.map(([key, name]) => h('label', { class: 'nodes-tick' }, h('input', { type: 'checkbox', name: key, checked: saved.api_formats[key] }), h('span', {}, name)))),
                h('fieldset', { name: 'contact' }, h('legend', {}, 'Without contact'),
                    h('label', {}, 'After ', minutes, ' minutes without the Coordinator, a computer uses only your organisation\'s own computing.')),
                h('div', { class: 'nodes-buttons' }, keep), asking);
            drawModels();
            drawPrograms();
            inside.replaceChildren(form, ...(saved.changed_at ? [h('p', { class: 'nodes-hint' }, `Last change: ${new Date(saved.changed_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}`)] : []));
        }

        async function refresh() {
            const [r, catalogue] = await Promise.all([call('GET', '/node-policy'), known().catch(() => [])]);
            if (r.ok) draw(r.data, catalogue);
            else inside.replaceChildren(h('p', { class: 'failed' }, failure(r)), button('Try again', refresh));
        }

        const box = h('section', { class: 'nodes-admin card' },
            h('h3', {}, 'Rules for the computers'),
            h('p', { class: 'nodes-hint' }, 'They count for every computer that joined this Coordinator. People can be stricter on their own computer, not looser.'),
            inside, status, others);
        box.refresh = () => {
            say('');
            // The form from before isn't left there: what somebody typed into it
            // would be gone when the answer comes.
            inside.replaceChildren(h('p', { class: 'nodes-hint' }, 'Looking…'));
            return Promise.all([refresh(), others.refresh()]);
        };
        return box;
    }

    const api = { alone, consequences, offered, panel, readyNow, stateOf, wrongWith };
    root.NodesAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
