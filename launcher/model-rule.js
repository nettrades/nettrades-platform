// =============================================================================
// FILE: launcher/model-rule.js
// PURPOSE:
//   "Which model answers in your organisation?" (#445): where an
//   administrator decides it, also for a workspace that needs its own rule
//   (docs/developer/model-rules.md). The Launcher shows it in Settings when
//   it administers a Coordinator. The Coordinator's admin console shows the
//   same panel: its image holds a copy of this file, model-rule.css and
//   dom.js.
//
//   First it says which engines run, with which models: they set the limits
//   of the choice. An RPC cluster, for example, has one model for everyone,
//   and nobody gets another one there for a single request.
//
//   Four cards say who chooses the model. Below them are only the settings of
//   the chosen card, and in words what the rule means (explain), before it is
//   saved too, also for the time when an engine is away. Nothing changes until
//   Save. The Coordinator checks a rule once more: when nothing runs its
//   model, or when somebody else changed a rule in the meantime, the panel
//   says so and asks.
//
//   The panel asks the Coordinator through call(method, path, body), which
//   the page provides: a promise of { ok, status, data }, with an error for a
//   person when the Coordinator didn't answer.
//
//   Loaded as a plain script after dom.js (ModelRule); the tests load the
//   functions without a page through module.exports.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const AUTO = 'auto';
    const EVERYONE = 'organisation';
    const TITLE = 'Which model answers in your organisation?';

    // The strictest first.
    const CHOICES = Object.freeze([
        {
            value: 'fixed', icon: '🎯', name: 'Always the same model',
            about: 'One model answers everything, for example the one trained on your own data. The most consistent answers.',
        },
        {
            value: 'listed', icon: '📋', name: 'People choose from your list',
            about: 'You decide which models are on it.',
        },
        {
            value: AUTO, icon: '⚡', name: 'The AI Router chooses',
            about: 'Every request goes to the best model of its list that can begin soon. Work goes on while an engine is away.',
        },
        {
            value: 'any', icon: '👥', name: 'People choose freely',
            about: 'Any model that runs. A new installation starts like this.',
        },
    ].map(Object.freeze));

    // The settings of a rule, and the rule of an organisation that made none.
    const OPEN = Object.freeze({ choice: 'any', models: [], default_model: null, other_models: 'refuse', temperature: null, seed: null });

    const unique = (list) => [...new Set(list.filter(Boolean))];
    const and = (names) => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`);
    const capital = (text) => text[0].toUpperCase() + text.slice(1);
    const settingsOf = (rule) => Object.fromEntries(Object.keys(OPEN).map((k) => [k, rule[k]]));
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

    // -------------------------------------------------------------------------
    // The engines: what there is to choose from
    // -------------------------------------------------------------------------
    const NODES = 'NODEs';
    const CLUSTER = 'RPC cluster';
    const engineName = (name) => ([NODES, CLUSTER].includes(name) ? `the ${name}` : name);

    /** The engines that have one of these models; engines: from GET /inference/engines. */
    const having = (models, engines) => engines.filter((e) => (e.models || []).some((m) => models.includes(m)));

    /** What there is to choose from, in one sentence. */
    function choiceNow(served) {
        if (!served.length) return 'No model runs here now, so no request gets an answer.';
        if (served.length === 1) return `One model runs here: ${served[0]}. For a choice, another engine has to run a second one.`;
        return `${served.length} models run here. No engine loads another one because a request asks for it.`;
    }

    /** What happens while an engine is away, when these are the models that may answer. */
    function whileAway(models, engines) {
        const have = having(models, engines);
        const [only] = have;
        if (have.length !== 1) return '';
        const which = models.length > 1 ? 'these models' : 'it';
        const away = only.kind === 'cluster'
            ? 'While one of its computers is missing, or the model is being loaded, nobody gets an answer, and people are told to ask again in half a minute.'
            : 'When that one fails, nobody gets an answer until it is back.';
        return `Only ${engineName(only.engine)} runs ${which}. ${away}`;
    }

    // -------------------------------------------------------------------------
    // Rules in words
    // -------------------------------------------------------------------------

    /** The rule in a few words. */
    function brief(rule) {
        if (rule.choice === 'fixed') return `always ${rule.models[0]}`;
        if (rule.choice === 'listed') return `people choose from ${and(rule.models)}`;
        return rule.choice === AUTO ? 'the AI Router chooses' : 'people choose freely';
    }

    /** The model of a request that names none, when the rule doesn't say, and why. */
    function usualModel({ usual, from, engines = [] }) {
        const why = { cluster: 'the RPC cluster runs it for everyone', setting: 'the installation is set up like this (NETTRADES_DEFAULT_MODEL)' }[from];
        if (usual) return `${usual} answers${why ? `: ${why}` : ''}`;
        const loaded = (engines.find((e) => e.engine === NODES) || {}).models || [];
        return loaded.length === 1 ? `${loaded[0]} answers: the NODEs have it loaded` : 'the model that the NODEs have loaded answers';
    }

    /**
     * What "the AI Router chooses" comes down to under a rule.
     * list: the names on the router's list; usual: the installation's default.
     */
    function routerChoice(rule, { list, usual }) {
        const from = rule.choice === 'listed' ? list.filter((m) => rule.models.includes(m)) : list;
        if (from.length > 1) return `the AI Router chooses from ${and(from)}`;
        if (from.length === 1) return `${from[0]} answers: it is the only one on the AI Router's list`;
        const instead = (rule.choice === 'listed' ? rule.models[0] : usual) || "the installation's default model";
        return `${instead} answers, because ${list.length ? 'none of your models is on' : 'nothing is on'} the AI Router's list`;
    }

    /**
     * What a rule does, in sentences. about: { list, usual, from, engines }:
     * the names on the AI Router's list, the installation's default model and
     * where it comes from, and the engines.
     */
    function explain(rule, about) {
        const { choice, models, default_model: first } = rule;
        const engines = about.engines || [];
        const lines = [];
        const router = () => routerChoice(rule, about);
        if (choice === 'fixed') {
            const have = having(models, engines).map((e) => engineName(e.engine));
            lines.push(`Every answer comes from ${models[0]}. When its engine fails, only another engine with the same model takes over${have.length > 1 ? `: it runs on ${and(have)}` : ''}.`);
            lines.push(whileAway(models, engines));
        } else if (choice === AUTO) {
            lines.push(`For every request ${router()}.`);
            const away = whileAway(about.list, engines);
            lines.push(away && `${away} A model of another engine on the list keeps work going.`);
        } else {
            lines.push(choice === 'listed' ? `People and applications choose from ${and(models)}.` : 'People and applications choose any model that runs.');
            const usual = first === AUTO ? router() : first ? `${first} answers` : usualModel(about);
            lines.push(`When a request names no model, ${usual}.`);
            lines.push(choice === 'listed' && whileAway(models, engines));
        }
        if (choice !== 'any') {
            const other = choice === 'fixed' ? models[0] : first === AUTO || choice === AUTO ? "the AI Router's choice" : first;
            lines.push(rule.other_models === 'refuse'
                ? 'A request for another model is refused. The message says what to ask for.'
                : `When a request names another model, ${other} answers instead, and the answer says which model wrote it.`);
        }
        const fixed = [['temperature', rule.temperature], ['seed', rule.seed]].filter(([, v]) => v !== null).map(([name, v]) => `${name} ${v}`);
        if (fixed.length) lines.push(`Every answer is written with ${and(fixed)}, whatever the request says.`);
        return lines.filter(Boolean);
    }

    /** What the Coordinator's preview says about a request, in sentences. */
    function foretell(answer, asked) {
        const lines = [];
        const [best, ...more] = answer.order;
        if (!best) lines.push(`It gets no answer: ${answer.refusal || 'no engine may answer it.'}`);
        else {
            const soon = best.first_token_ms ? `, probably after ${(best.first_token_ms / 1000).toFixed(1)} seconds` : '';
            lines.push(`${best.model} answers, on ${engineName(best.engine)}${soon}.`);
        }
        if (answer.replaced) lines.push(`${asked} doesn't: ${answer.replaced}.`);
        const next = more.filter((p) => p.tried);
        if (next.length) lines.push(`If that fails: ${and(next.map((p) => `${p.model} on ${engineName(p.engine)}`))}.`);
        const out = unique(answer.excluded.map((e) => `${engineName(e.engine)} (${e.reason})`));
        if (out.length) lines.push(`Not asked: ${out.join(', ')}.`);
        return lines;
    }

    // -------------------------------------------------------------------------
    // The Coordinator's answers, and the form
    // -------------------------------------------------------------------------

    /**
     * What the panel shows, from GET /model-rules, GET /router-policy and GET
     * /inference/engines. The last one may be missing (null): the panel then
     * says nothing about the engines.
     */
    function viewOf(rules, router, engines = null) {
        const scope = (id, name, rule) => ({
            id, name, own: !!rule, rule: settingsOf(rule || rules.organisation),
            idle: rule ? rule.not_served_now : [], by: rule ? rule.changed_by_name : '', at: rule ? rule.changed_at : null,
        });
        const workspaces = [
            ...rules.workspaces.map((w) => scope(w.workspace_id, w.name, w)),
            ...rules.workspaces_without_a_rule.map((w) => scope(w.workspace_id, w.name, null)),
        ].sort((a, b) => a.name.localeCompare(b.name));
        return {
            version: rules.version, router, served: rules.served_models,
            usual: rules.installation_default || '', from: rules.installation_default_from || '',
            engines: engines ? engines.engines : [], kinds: engines ? engines.kinds : {},
            scopes: [scope(EVERYONE, 'Everyone', rules.organisation), ...workspaces],
        };
    }

    /** What an administrator fills in, starting from a rule. Each card keeps its own part, so looking at another one loses nothing. */
    function formOf(rule, router) {
        const is = (choice) => rule.choice === choice;
        const text = (v) => (v === null ? '' : String(v));
        return {
            choice: rule.choice,
            model: is('fixed') ? rule.models[0] : '',
            models: is('listed') ? [...rule.models] : [],
            first: is('listed') ? rule.default_model : '',
            usual: is('any') ? rule.default_model || '' : '',
            others: is('any') ? 'use_default' : rule.other_models,
            temperature: text(rule.temperature),
            seed: text(rule.seed),
            list: router.auto_models.map((e) => ({ ...e })),
        };
    }

    /** The rule of a form, or what is still missing: { rule, problem }. */
    function ruleOf(form) {
        const number = (text) => (text.trim() === '' ? null : Number(text));
        const temperature = number(form.temperature);
        const seed = number(form.seed);
        const problem = (form.choice === 'fixed' && !form.model && 'Choose the model.')
            || (form.choice === 'listed' && !form.models.length && 'Tick at least one model.')
            || (temperature !== null && !(temperature >= 0 && temperature <= 2) && 'The temperature is a number from 0 to 2.')
            || (seed !== null && !(Number.isInteger(seed) && seed >= 0 && seed < 2 ** 31) && 'The seed is a whole number from 0 to 2147483647.')
            || '';
        const chosen = {
            fixed: () => ({ models: [form.model], default_model: form.model }),
            listed: () => ({ models: form.models, default_model: form.first }),
            auto: () => ({ models: [], default_model: AUTO }),
            any: () => ({ models: [], default_model: form.usual || null }),
        }[form.choice]();
        const other_models = form.choice === 'any' ? 'refuse' : form.others;
        return { rule: { choice: form.choice, ...chosen, other_models, temperature, seed }, problem };
    }

    // -------------------------------------------------------------------------
    // The panel
    // -------------------------------------------------------------------------
    const when = (at) => {
        const d = new Date(at || NaN);
        return Number.isNaN(d.getTime()) ? '' : ` on ${d.toLocaleString([], { dateStyle: 'long', timeStyle: 'short' })}`;
    };
    const set = (by, at) => `Set${by ? ` by ${by}` : ''}${when(at)}.`;
    const option = (value, text, chosen) => h('option', { value, selected: value === chosen }, text);

    /** An answer, with the Coordinator's reason when it refused: { ok: false, error, status, code }. */
    function understood(r) {
        if (r.ok) return r;
        const detail = r.data && r.data.detail;
        const said = detail && (typeof detail === 'string' ? detail : detail.error);
        return { ok: false, status: r.status, code: (detail && detail.code) || '', error: said || r.error || `the Coordinator answered HTTP ${r.status}` };
    }

    /** The panel. It is empty until refresh(), which the page calls whenever it shows the panel: it reads everything again. */
    function panel({ call: send }) {
        const call = async (...request) => understood(await send(...request));
        const box = h('section', { class: 'card model-rule', 'aria-label': TITLE });
        const result = h('ul', { class: 'model-rule-result' });
        const status = h('p', { class: 'model-rule-status', role: 'status' });
        const buttons = h('div', { class: 'model-rule-buttons' });
        const asking = h('div', { class: 'model-rule-question' });
        const opened = new Set(); // the parts that are folded out
        let view, scope, form, added;

        const here = () => view.scopes.find((s) => s.id === scope);
        const names = () => unique([...view.served, ...added, form.model, ...form.models, form.usual !== AUTO && form.usual, ...form.list.map((e) => e.model)]).sort();
        const about = () => ({ list: form.list.map((e) => e.model), usual: view.usual, from: view.from, engines: view.engines });
        const listChanged = () => !same(form.list, view.router.auto_models);
        const runs = (model) => view.served.includes(model);
        const say = (text, failed = false) => {
            status.textContent = text;
            status.classList.toggle('failed', failed);
        };

        /** Shows everything again after a change, with the keyboard where it was. */
        function change(edit) {
            const key = box.contains(document.activeElement) ? document.activeElement.dataset.key : '';
            edit();
            draw();
            say('');
            if (key) [...box.querySelectorAll('[data-key]')].find((e) => e.dataset.key === key)?.focus();
        }

        // --- the parts ---
        const field = (label, input, help) => h('label', { class: 'model-rule-field' }, h('span', {}, label), input, help && h('small', {}, help));
        const tick = (key, label, checked, edit) => h('label', { class: 'model-rule-tick' },
            h('input', { type: 'checkbox', 'data-key': key, checked, change: (e) => change(() => edit(e.target.checked)) }), h('span', {}, label));
        const where = (model) => having([model], view.engines).map((e) => e.engine).join(', ');
        const idle = (model) => h('em', {}, runs(model) ? where(model) && ` · ${where(model)}` : " doesn't run now");
        const label = (model) => (runs(model) ? [model, where(model)].filter(Boolean).join(' · ') : `${model} (doesn't run now)`);
        const select = (key, value, options, edit) => h('select', { 'data-key': key, change: (e) => change(() => edit(e.target.value)) },
            options.map(([v, text]) => option(v, text, value)));
        const fold = (key, title, ...inside) => h('details', {
            open: opened.has(key),
            toggle: (e) => { if (e.target.open) opened.add(key); else opened.delete(key); },
        }, h('summary', {}, title), inside);

        const forWhom = () => view.scopes.length > 2 && field('For', select('scope', scope,
            view.scopes.map((s) => [s.id, s.id === EVERYONE || !s.own ? s.name : `${s.name} (its own rule)`]),
            (id) => { scope = id; start(); }));

        function inForce() {
            const s = here();
            const missing = s.idle.length > 0 && `${and(s.idle)} ${s.idle.length > 1 ? "don't" : "doesn't"} run now.`;
            return h('p', { class: 'model-rule-now' },
                s.own ? `Now: ${brief(s.rule)}. ${s.at ? set(s.by, s.at) : ''}` : `${s.name} follows everyone's rule: ${brief(s.rule)}.`,
                missing && h('strong', {}, ` ⚠️ ${missing}`));
        }

        /** The engines, their models and what each kind can do: the limits of the choice. */
        function whatRuns() {
            if (!view.engines.length) return null;
            const kind = (e) => view.kinds[e.kind] || { name: e.kind, models: '', change: '', limits: [] };
            const place = (e) => (e.kind === 'cluster' ? `on the RPC cluster ${e.name}: one model for everyone`
                : `on ${engineName(e.engine)}${['vllm', 'sglang', 'dynamo'].includes(e.kind) ? ` (${kind(e).name})` : ''}`);
            const models = (e) => {
                const names = e.models || [];
                return names.length > 6 ? `${names.slice(0, 5).join(', ')} and ${names.length - 5} more` : and(names) || 'not known yet';
            };
            const state = (e) => h('span', { class: e.usable ? 'model-rule-ready' : 'model-rule-away' }, e.usable ? '✓ ready' : `Not now: ${e.why_not}`);
            const present = [...new Map(view.engines.map((e) => [e.kind, kind(e)])).entries()];
            return h('section', { class: 'model-rule-engines', 'aria-label': 'What runs here now' }, h('strong', {}, 'What runs here now'),
                h('ul', {}, view.engines.map((e) => h('li', {},
                    h('span', { class: 'model-rule-engine' }, h('strong', {}, models(e)), h('small', {}, place(e))),
                    state(e)))),
                h('p', {}, choiceNow(view.served)),
                fold('kinds', 'What each engine can do', h('dl', {}, present.map(([, k]) => [
                    h('dt', {}, `${capital(k.name)}. ${k.models === 'several' ? 'Several models at a time.' : 'One model at a time.'}`),
                    h('dd', {}, h('ul', {}, [k.change && `Another model: ${k.change}`, ...k.limits].filter(Boolean).map((line) => h('li', {}, line)))),
                ]))));
        }

        const cards = () => h('fieldset', { class: 'model-rule-cards' }, h('legend', {}, 'Who chooses the model?'),
            CHOICES.map((c) => h('label', { class: 'model-rule-card', 'data-choice': c.value },
                h('input', {
                    type: 'radio', name: 'model-rule-choice', value: c.value, 'data-key': `choice-${c.value}`, checked: form.choice === c.value,
                    change: () => change(() => {
                        form.choice = c.value;
                        if (c.value === 'fixed' && !form.model && view.served.length === 1) [form.model] = view.served;
                    }),
                }),
                h('strong', {}, `${c.icon} ${c.name}`), h('span', {}, c.about),
                here().own && here().rule.choice === c.value && h('small', {}, '✓ In force'))));

        /** The settings of the chosen card. */
        const settings = () => ({
            fixed: () => [
                field('Model', select('model', form.model, [['', 'Choose a model…'], ...names().map((m) => [m, label(m)])], (m) => { form.model = m; })),
                byName(),
            ],
            listed: () => [
                h('fieldset', {}, h('legend', {}, 'Your list'),
                    names().map((m) => tick(`tick-${m}`, [m, idle(m)], form.models.includes(m), (on) => {
                        form.models = on ? [...form.models, m] : form.models.filter((x) => x !== m);
                        if (form.first !== AUTO && !form.models.includes(form.first)) form.first = form.models[0] || '';
                    }))),
                byName(),
                form.models.length > 0 && field('When a request names no model', select('first', form.first,
                    [...form.models.map((m) => [m, `${m} answers`]), [AUTO, 'the AI Router chooses one of them']], (m) => { form.first = m; })),
                form.first === AUTO && routerList(),
            ],
            auto: () => [routerList(), byName()],
            any: () => [
                field('When a request names no model', select('usual', form.usual,
                    [['', view.usual ? `${view.usual} answers` : 'the model that the NODEs have loaded answers'],
                        ...names().filter((m) => m !== view.usual).map((m) => [m, `${label(m)} answers`]), [AUTO, 'the AI Router chooses']],
                    (m) => { form.usual = m; })),
                form.usual === AUTO && routerList(),
                byName(),
            ],
        }[form.choice]());

        /** A model that doesn't run yet can't be chosen from a list, so its name is typed. */
        function byName() {
            const input = h('input', { type: 'text', placeholder: 'acme-assistant@v3', 'aria-label': 'Name of the model', 'data-key': 'by-name', maxlength: 200 });
            const add = () => {
                const name = input.value.trim();
                if (!name) return;
                change(() => {
                    added.push(name);
                    if (form.choice === 'fixed') form.model = name;
                    if (form.choice === 'listed' && !form.models.includes(name)) {
                        form.models.push(name);
                        form.first = form.first || name;
                    }
                    if (form.choice === AUTO) addToList(name);
                });
            };
            input.addEventListener('keydown', (e) => { if (e.key === 'Enter') add(); });
            return fold('by-name', "A model that doesn't run yet", h('div', { class: 'model-rule-row' }, input, h('button', { type: 'button', class: 'btn btn-secondary', click: add }, 'Add')));
        }

        const addToList = (model) => {
            if (!form.list.some((e) => e.model === model)) form.list.push({ model, images: false, tools: true, context_tokens: null });
        };

        /** The AI Router's own list: one for the organisation, the best model first. */
        function routerList() {
            const move = (from, to) => change(() => form.list.splice(to, 0, ...form.list.splice(from, 1)));
            const button = (key, text, title, disabled, click) => h('button', { type: 'button', class: 'model-rule-small', 'data-key': key, title, 'aria-label': title, disabled, click }, text);
            const others = names().filter((m) => !form.list.some((e) => e.model === m));
            return h('fieldset', {}, h('legend', {}, "The AI Router's list, the best model first"),
                h('ol', { class: 'model-rule-router' }, form.list.map((e, i) => h('li', {},
                    h('span', { class: 'model-rule-model' }, e.model, idle(e.model),
                        form.choice === 'listed' && !form.models.includes(e.model) && h('em', {}, ' is not on your list')),
                    tick(`images-${e.model}`, 'reads pictures', e.images, (on) => { e.images = on; }),
                    tick(`tools-${e.model}`, 'uses tools', e.tools, (on) => { e.tools = on; }),
                    button(`up-${e.model}`, '↑', `Move ${e.model} up`, i === 0, () => move(i, i - 1)),
                    button(`down-${e.model}`, '↓', `Move ${e.model} down`, i === form.list.length - 1, () => move(i, i + 1)),
                    button(`out-${e.model}`, '✕', `Take ${e.model} off the list`, false, () => change(() => form.list.splice(i, 1)))))),
                others.length > 0 && select('add', '', [['', 'Add a model…'], ...others.map((m) => [m, label(m)])], (m) => { if (m) addToList(m); }),
                h('small', { class: 'model-rule-help' }, 'The first model that can begin soon answers. There is one list for the whole organisation.'));
        }

        function otherModels() {
            if (form.choice === 'any') return null;
            const who = form.choice === 'fixed' ? form.model || 'your model' : form.choice === AUTO || form.first === AUTO ? "the AI Router's choice" : form.first || 'your list';
            const radio = (value, text, help) => h('label', { class: 'model-rule-tick' },
                h('input', { type: 'radio', name: 'model-rule-others', 'data-key': `others-${value}`, checked: form.others === value, change: () => change(() => { form.others = value; }) }),
                h('span', {}, text, h('small', {}, help)));
            return h('fieldset', {}, h('legend', {}, 'When a request names another model'),
                radio('use_default', `Answer it with ${who}`, 'For applications that have a model name built in. The answer says which model wrote it.'),
                radio('refuse', 'Refuse it', 'The message says which model to ask for.'));
        }

        function evenAnswers() {
            const number = (key, max, step) => h('input', {
                type: 'number', min: 0, max, step, value: form[key], 'data-key': key, placeholder: 'as the request says', input: (e) => { form[key] = e.target.value; tell(); say(''); },
            });
            return fold('even', 'Less variation in the answers',
                h('div', { class: 'model-rule-row' }, field('Temperature', number('temperature', 2, 0.1), '0 varies least, 1 is lively'), field('Seed', number('seed', 2 ** 31 - 1, 1), 'any whole number')),
                h('small', { class: 'model-rule-help' }, 'One model gives the same knowledge and style every time, but not always the same words: a busy engine writes several answers at once.'));
        }

        function tryIt() {
            const asked = h('input', { type: 'text', placeholder: 'none', maxlength: 200, 'aria-label': 'Model that the request names' });
            const images = h('input', { type: 'checkbox' });
            const tools = h('input', { type: 'checkbox' });
            const out = h('ul', { class: 'model-rule-result', role: 'status' });
            const look = async () => {
                const { rule, problem } = ruleOf(form);
                if (problem) return out.replaceChildren(h('li', { class: 'failed' }, problem));
                const r = await call('POST', '/inference/route-preview', {
                    model: asked.value.trim() || null, images: images.checked, tools: tools.checked, rule, workspace_id: scope === EVERYONE ? null : scope,
                });
                return out.replaceChildren(...(r.ok ? foretell(r.data, asked.value.trim()).map((line) => h('li', {}, line)) : [h('li', { class: 'failed' }, r.error)]));
            };
            return fold('try', 'Try it: what happens to a request?',
                h('div', { class: 'model-rule-row' }, field('It names the model', asked),
                    h('label', { class: 'model-rule-tick' }, images, h('span', {}, 'has pictures')), h('label', { class: 'model-rule-tick' }, tools, h('span', {}, 'has tools')),
                    h('button', { type: 'button', class: 'btn btn-secondary', click: look }, 'Show')),
                out, h('small', { class: 'model-rule-help' }, "Nothing is sent to a model. It uses what is filled in above, also before you save it. The AI Router's list counts once it is saved."));
        }

        function history() {
            const list = h('ul', { class: 'model-rule-changes' });
            const load = async () => {
                const r = await call('GET', '/model-rules/changes?limit=20');
                if (!r.ok) return list.replaceChildren(h('li', { class: 'failed' }, r.error));
                return list.replaceChildren(...(r.data.changes.length ? r.data.changes.map(entry) : [h('li', {}, 'No rule was made yet.')]));
            };
            const entry = (c) => {
                const everyone = c.scope === EVERYONE;
                const rule = c.rule || (everyone ? OPEN : null);
                const known = view.scopes.some((s) => s.id === c.scope);
                return h('li', {},
                    h('span', {}, h('strong', {}, `${everyone ? 'Everyone' : c.workspace_name || 'A workspace'}: ${rule ? brief(rule) : "follows everyone's rule"}`), h('small', {}, set(c.changed_by_name, c.changed_at))),
                    rule && known && h('button', {
                        type: 'button', class: 'btn btn-secondary', click: () => {
                            scope = c.scope;
                            form = formOf(rule, view.router);
                            draw();
                            say('This rule is filled in above. Save it to use it again.');
                            box.scrollIntoView({ block: 'start' });
                        },
                    }, 'Use again'));
            };
            const part = fold('history', 'Earlier rules', list);
            part.addEventListener('toggle', () => { if (part.open) load(); });
            return part;
        }

        // --- what it means, and Save ---
        function tell() {
            const { rule, problem } = ruleOf(form);
            const changed = !same(rule, here().rule) || listChanged();
            result.replaceChildren(...(problem ? [h('li', { class: 'model-rule-missing' }, problem)] : explain(rule, about()).map((line) => h('li', {}, line))));
            const who = scope === EVERYONE ? '' : ` for ${here().name}`;
            buttons.replaceChildren(...[
                h('button', { type: 'button', class: 'btn btn-primary', 'data-key': 'save', disabled: !changed || !!problem, click: () => save() }, `Save${who}`),
                changed && h('button', { type: 'button', class: 'btn btn-secondary', click: () => { start(); draw(); say(''); } }, 'Go back to the rule in force'),
                scope !== EVERYONE && here().own && h('button', { type: 'button', class: 'btn btn-secondary', click: remove }, "Follow everyone's rule again"),
                changed && h('span', { class: 'model-rule-unsaved' }, 'Not saved yet'),
            ].filter(Boolean));
        }

        function draw() {
            asking.replaceChildren();
            box.replaceChildren(...[
                h('h3', {}, TITLE),
                h('p', { class: 'model-rule-intro' }, 'It applies to people, applications and agents, from their next message. A model on a person\'s own computer stays that person\'s choice.'),
                whatRuns(), forWhom(), inForce(), cards(),
                h('div', { class: 'model-rule-settings' }, settings(), otherModels(), evenAnswers()),
                h('div', { class: 'model-rule-meaning' }, h('strong', {}, 'What this means'), result),
                buttons, asking, status, tryIt(), history(),
            ].filter(Boolean));
            tell();
        }

        /** The form starts from the rule in force. */
        function start() {
            form = formOf(here().rule, view.router);
            added = [];
        }

        const busy = (is) => { for (const b of buttons.children) if ('disabled' in b) b.disabled = is; };

        /** Asks before something that may be a mistake: a promise of true or false. */
        function ask(title, text, yes) {
            busy(true);
            return new Promise((resolve) => {
                const answer = (value) => { asking.replaceChildren(); tell(); resolve(value); };
                const no = h('button', { type: 'button', class: 'btn btn-primary', click: () => answer(false) }, 'Go back');
                asking.replaceChildren(h('strong', {}, title), h('p', {}, text),
                    h('div', { class: 'model-rule-buttons' }, h('button', { type: 'button', class: 'btn btn-secondary', click: () => answer(true) }, yes), no));
                no.focus();
            });
        }

        async function save(evenIfIdle = false) {
            const { rule } = ruleOf(form);
            let notSaved = 'Not saved';
            say('Saving…');
            busy(true);
            if (listChanged()) {
                const { failover, max_attempts, wait_target_ms, first_token_limit_seconds } = view.router;
                const r = await call('PUT', '/router-policy', { failover, max_attempts, wait_target_ms, first_token_limit_seconds, auto_models: form.list });
                if (!r.ok) return failed(r);
                view.router = r.data;
                notSaved = "The AI Router's list is saved, but not the rule";
            }
            if (!same(rule, here().rule) || !here().own) {
                const r = await call('PUT', `/model-rules/${scope}?version=${view.version}${evenIfIdle ? '&even_if_not_served=true' : ''}`, rule);
                if (!r.ok && r.code === 'not_served') {
                    say('');
                    const idleModels = unique([...rule.models, rule.default_model]).filter((m) => m !== AUTO && !runs(m));
                    const yes = await ask(`${and(idleModels)} ${idleModels.length > 1 ? "don't" : "doesn't"} run now`,
                        'Until it runs, requests get no answer. Check the name, or save the rule now and start the model afterwards.', 'Save anyway');
                    return yes ? save(true) : undefined;
                }
                if (!r.ok) return failed(r, notSaved);
            }
            await refresh();
            return say('Saved. It applies from the next message, also in conversations that are open.');
        }

        async function remove() {
            busy(true);
            const { name } = here();
            const r = await call('DELETE', `/model-rules/${scope}?version=${view.version}`);
            if (!r.ok) return failed(r);
            await refresh();
            return say(`${name} follows everyone's rule again.`);
        }

        async function failed(r, notSaved = 'Not saved') {
            if (r.code !== 'changed_meanwhile') {
                tell();
                return say(`${notSaved}: ${r.error}`, true);
            }
            const mine = form;
            await refresh();
            if (view) change(() => { form = mine; });
            return say(`${notSaved}: somebody else changed a rule in the meantime. The rule in force is above; your own choice is still filled in. Save again to use yours.`, true);
        }

        async function refresh() {
            const [rules, router, engines] = await Promise.all([call('GET', '/model-rules'), call('GET', '/router-policy'), call('GET', '/inference/engines')]);
            const bad = [rules, router].find((r) => !r.ok);
            if (bad) {
                view = null;
                box.replaceChildren(h('h3', {}, TITLE),
                    h('p', { class: 'failed' }, bad.status === 404 ? 'This Coordinator is too old for rules. Update it first.' : capital(bad.error)),
                    h('button', { type: 'button', class: 'btn btn-secondary', click: refresh }, 'Try again'));
                return;
            }
            view = viewOf(rules.data, router.data, engines.ok ? engines.data : null);
            if (!here()) scope = EVERYONE;
            start();
            draw();
        }

        say('');
        box.append(h('h3', {}, TITLE), h('p', {}, 'Loading…'));
        box.refresh = refresh;
        return box;
    }

    const api = { CHOICES, OPEN, brief, choiceNow, explain, foretell, understood, viewOf, formOf, ruleOf, panel };
    root.ModelRule = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
