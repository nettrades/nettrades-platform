// =============================================================================
// FILE: launcher/workflow-step.js
// PURPOSE:
//   What can be set for one step of a workflow (#977), beside the picture:
//
//     WorkflowStep.form(step, { workflow, kind, systems, assistants, models, change })
//     WorkflowStep.start(workflow, { change })    what the person fills in first
//     WorkflowStep.result(value)                  what a step gave, to read
//
//   THE SERVER SAYS WHICH FIELDS a kind of step has, and how each is asked for
//   (KINDS in src/core/workflow_format.py). MAKE below has one function for each
//   way of asking. So a new kind of step needs no new page. A field in a way that
//   this page doesn't know is shown as it is kept, and never lost.
//
//   change(step, what) is called with a new step for each change. what is the
//   name of the field: typing a sentence is one step for "undo".
//
//   Every text goes into the page as text (dom.js). The image of the web pages
//   holds a copy of this file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, explained, WorkflowOutline */
/* exported WorkflowStep */

(function (root) {
    'use strict';

    const IS = { equal: 'is', not_equal: 'is not', more: 'is more than', less: 'is less than', contains: 'contains', empty: 'is empty', not_empty: 'is not empty' };
    const ALONE = ['empty', 'not_empty'];
    const ALL = '(all)';

    const choice = (options, value, change) => {
        const el = h('select', { change: () => change(el.value) }, options.map(([v, name]) => h('option', { value: v }, name)));
        // One that isn't there any more stays chosen until somebody takes another.
        if (value && !options.some(([v]) => v === value)) el.append(h('option', { value }, `${value} (not there now)`));
        el.value = value || '';
        return el;
    };

    /** A name for a field, from the words that somebody typed: "Order no." is order_no. */
    function plain(words) {
        const name = words.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40);
        return /^[a-z]/.test(name) ? name : name ? `f_${name}`.slice(0, 40) : '';
    }

    /** A text box, with the values of earlier steps to put in where the cursor is. */
    function withValues(box, { values }, put) {
        box.addEventListener('input', () => put(box.value));
        if (!values.length) return box;
        const more = h('details', { class: 'workflow-values' }, h('summary', {}, 'Put in a value'),
            h('div', {}, values.map((v) => h('button', {
                type: 'button', click: () => {
                    const [from, to] = [box.selectionStart, box.selectionEnd];
                    box.setRangeText(`{{${v.path}}}`, from, to, 'end');
                    more.open = false;
                    box.focus();
                    put(box.value);
                },
            }, v.name))));
        return [box, more];
    }

    /** { way of asking: (value, put, context, step) => the input, or [input, what goes below it] } */
    const MAKE = {
        line: (value, put, context) => withValues(h('input', { type: 'text', value: value ?? '' }), context, (v) => put(v || undefined)),
        long(value, put, context) {
            const box = h('textarea', { rows: 7 });
            box.value = value || '';
            return withValues(box, context, (v) => put(v || undefined));
        },
        number(value, put) {
            const box = h('input', { type: 'number', min: 1, max: 100, value: value ?? '', placeholder: '25' });
            box.addEventListener('input', () => put(box.value === '' ? undefined : Number(box.value)));
            return box;
        },
        value: (value, put, { values }) => choice([['', 'Choose …'], ...values.map((v) => [`{{${v.path}}}`, v.name])], value, (v) => put(v || undefined)),
        list: (value, put, { values }) => choice([['', 'Choose …'], ...values.filter((v) => v.list).map((v) => [`{{${v.path}}}`, v.name])], value, (v) => put(v || undefined)),
        choice: (value, put) => choice(Object.entries(IS), value, put),
        model(value, put, { models }) {
            const list = h('datalist', { id: 'workflow-models' }, models.map((m) => h('option', { value: m })));
            const box = h('input', { type: 'text', list: 'workflow-models', value: value || '', placeholder: 'The rules choose' });
            box.addEventListener('input', () => put(box.value.trim() || undefined));
            return [box, list];
        },
        assistant: (value, put, { assistants }) => choice([['', 'None'], ...assistants.map((a) => [a.assistant_id, a.name])], value, (v) => put(v || undefined)),
        documents(value, put, _, step) {
            const only = step.kind === 'documents';
            const chosen = value && value.file_ids && value.file_ids.length;
            const el = choice([['', only ? 'All documents of the workspace' : 'None'], ...(only ? [] : [[ALL, 'All documents of the workspace']]), ...(chosen ? [['some', `${chosen} chosen documents`]] : [])],
                chosen ? 'some' : value && !only ? ALL : '', (v) => put(v === 'some' ? value : v === ALL ? {} : undefined));
            return el;
        },
        capability(value, put, { systems }) {
            if (!systems.length && !value) return [choice([['', 'No system is connected']], '', () => {}), h('small', {}, 'An administrator connects one under Connections.')];
            return choice([['', 'Choose …'], ...systems.map((s) => [s.capability, `${s.about || s.capability} (${s.titles.join(', ')})`])], value, (v) => put(v || undefined, { arguments: undefined }));
        },
        arguments(value, put, context, step) {
            const system = context.systems.find((s) => s.capability === step.capability);
            const takes = Object.entries((system && system.takes) || {});
            const now = value || {};
            const set = (name, v) => {
                const next = { ...now, [name]: v };
                if (v === undefined || v === '') delete next[name];
                Object.keys(now).forEach((k) => delete now[k]);
                Object.assign(now, next);
                put(Object.keys(now).length ? { ...now } : undefined);
            };
            if (!takes.length) return Object.keys(now).length ? MAKE.other(value, put) : h('p', { class: 'workflow-quiet' }, 'Choose first what to ask for.');
            return h('div', { class: 'workflow-arguments' }, takes.map(([name, type]) => {
                const label = name.replaceAll('_', ' ');
                if (type === 'bool') return labelled(label, choice([['', 'Either'], ['true', 'Yes'], ['false', 'No']], now[name] === undefined ? '' : String(now[name]), (v) => set(name, v === '' ? undefined : v === 'true')));
                if (type === 'list' || type === 'dict') return labelled(label, MAKE.other(now[name], (v) => set(name, v)));
                // A whole number is sent as one, and a value of a step stays what it is.
                return labelled(label, MAKE.line(now[name], (v) => set(name, type === 'int' && /^\d+$/.test(v || '') ? Number(v) : v), context));
            }));
        },
        gives(value, put) {
            const how = !value ? 'text' : value.list ? 'list' : 'fields';
            const rows = Object.entries((value && value.fields) || {});
            const box = h('div', { class: 'workflow-gives' });
            const send = (way, next) => put(way === 'text' ? undefined : { fields: Object.fromEntries(next.filter(([n]) => n)), list: way === 'list' });
            const el = choice([['text', 'A text'], ['fields', 'Fields'], ['list', 'A list of entries']], how, (way) => send(way, way === 'text' ? [] : rows.length ? rows : [['name', 'name']], true));
            if (how !== 'text') {
                box.append(...rows.map(([name, about], n) => {
                    const words = h('input', { type: 'text', value: about === name ? name.replaceAll('_', ' ') : about, 'aria-label': `Field ${n + 1}`, placeholder: 'For example: amount in euros' });
                    words.addEventListener('change', () => { const next = [...rows]; next[n] = [name.startsWith('field') ? plain(words.value) || name : name, words.value.trim() || name]; send(how, next); });
                    return h('span', { class: 'workflow-field-row' }, words, h('code', {}, name), h('button', { type: 'button', class: 'workflow-quiet-button', 'aria-label': `Remove ${name}`, title: 'Remove', click: () => send(how, rows.filter((_, i) => i !== n)) }, '✕'));
                }), h('button', { type: 'button', class: 'workflow-quiet-button', click: () => { const taken = new Set(rows.map(([n]) => n)); send(how, [...rows, [WorkflowOutline.freeId(taken, 'field'), 'a new field']]); } }, '+ Another field'));
            }
            return [el, box];
        },
        /** As it is kept, for what this page doesn't know. */
        other(value, put) {
            const box = h('textarea', { rows: 4, spellcheck: 'false' });
            box.value = value === undefined ? '' : JSON.stringify(value, null, 2);
            box.addEventListener('change', () => {
                box.setCustomValidity('');
                try { put(box.value.trim() ? JSON.parse(box.value) : undefined); } catch { box.setCustomValidity('This isn\'t complete: check quotes and brackets.'); box.reportValidity(); }
            });
            return box;
        },
    };

    let named = 0;
    function labelled(name, made) {
        const [input, ...below] = [made].flat();
        input.id = input.id || `workflow-argument-${named += 1}`;
        return h('div', { class: 'connections-field' }, h('label', { for: input.id }, name.charAt(0).toUpperCase() + name.slice(1)), input, below);
    }

    /** The fields of a step. context.change(step, what). */
    function form(step, context) {
        const { kind } = context;
        let now = step;
        const put = (name) => (value, also = {}) => {
            now = { ...now, [name]: value, ...also };
            for (const k of Object.keys(now)) if (now[k] === undefined) delete now[k];
            // Some fields decide which others there are: then the form is made again.
            context.change(now, name, name === 'capability' || name === 'is' || name === 'gives');
        };
        const title = h('input', { type: 'text', maxlength: 80, value: step.title });
        title.addEventListener('input', () => put('title')(title.value));
        const fields = ((kind && kind.fields) || Object.keys(step).filter((k) => !['id', 'kind', 'v', 'title', ...WorkflowOutline.holds(step)].includes(k)).map((name) => ({ name, about: name, form: 'other' })))
            .filter((f) => !(f.name === 'than' && ALONE.includes(step.is)));
        const make = (f) => {
            const [input, ...below] = [(MAKE[f.form] || MAKE.other)(step[f.name], put(f.name), context, step)].flat();
            const name = f.about;
            const box = f.more ? explained(name, f.more, input) : labelled(name, input);
            box.append(...below);
            return box;
        };
        // What most people leave as it is comes last, and is closed.
        const rare = fields.filter((f) => ['model', 'assistant', 'documents', 'most'].includes(f.name) && step[f.name] === undefined && step.kind !== 'documents');
        const often = fields.filter((f) => !rare.includes(f));
        return h('div', { class: 'workflow-form' },
            labelled('Name', title), often.map(make),
            rare.length > 0 && h('details', {}, h('summary', {}, 'More settings'), h('div', { class: 'workflow-form' }, rare.map(make))),
            !kind && h('p', { class: 'workflow-quiet' }, 'This page doesn\'t know this kind of step yet. It stays as it is.'));
    }

    /** What the person fills in before the first step. */
    function start(workflow, { change }) {
        const asks = workflow.asks || [];
        const send = (next, what, again) => change({ ...workflow, asks: next }, what, again);
        return h('div', { class: 'workflow-form' },
            h('p', { class: 'workflow-quiet' }, 'Whoever begins the workflow is asked for this. The steps can use the answers.'),
            asks.map((a, n) => {
                const label = h('input', { type: 'text', maxlength: 200, value: a.label, 'aria-label': `Question ${n + 1}` });
                label.addEventListener('input', () => send(asks.map((o, i) => (i === n ? { ...o, label: label.value } : o)), `ask ${a.name}`));
                const needed = h('input', { type: 'checkbox', ...(a.needed !== false && { checked: '' }), change: () => send(asks.map((o, i) => (i === n ? { ...o, needed: needed.checked } : o)), '') });
                return h('div', { class: 'workflow-ask' }, label,
                    h('label', { class: 'workflow-tick' }, needed, 'Has to be filled in'),
                    h('button', { type: 'button', class: 'workflow-quiet-button', click: () => send(asks.filter((_, i) => i !== n), '', true) }, 'Remove'));
            }),
            h('button', { type: 'button', class: 'btn btn-secondary', click: () => send([...asks, { name: WorkflowOutline.freeId(new Set(asks.map((a) => a.name)), 'question'), label: 'A new question', needed: true }], '', true) }, '+ Ask for something'));
    }

    const shown = (v) => (v === null || v === undefined || v === '' ? '–' : typeof v === 'object' ? JSON.stringify(v) : String(v));

    /** What a step gave: a text, a table of entries, or fields. */
    function result(value) {
        if (value === null || value === undefined) return h('p', { class: 'workflow-quiet' }, 'Nothing.');
        if (Array.isArray(value) && value.length && value.every((v) => v && typeof v === 'object' && !Array.isArray(v))) {
            const names = [...new Set(value.flatMap(Object.keys))].slice(0, 12);
            return h('div', { class: 'workflow-table' }, h('table', {}, h('thead', {}, h('tr', {}, names.map((n) => h('th', {}, n.replaceAll('_', ' '))))),
                h('tbody', {}, value.map((row) => h('tr', {}, names.map((n) => h('td', {}, shown(row[n]))))))));
        }
        if (Array.isArray(value)) return value.length ? h('ol', { class: 'workflow-entries' }, value.map((v) => h('li', {}, shown(v)))) : h('p', { class: 'workflow-quiet' }, 'No entries.');
        if (typeof value === 'object') return h('dl', { class: 'workflow-facts' }, Object.entries(value).flatMap(([k, v]) => [h('dt', {}, k.replaceAll('_', ' ')), h('dd', {}, shown(v))]));
        return h('p', { class: 'workflow-text' }, shown(value));
    }

    /** One line about a step, for its card. */
    function about(step, workflow, systems = []) {
        const say = (text) => WorkflowOutline.readable(workflow, text).replace(/\s+/g, ' ');
        if (step.kind === 'if') return step.value ? `${say(step.value)} ${IS[step.is] || ''} ${ALONE.includes(step.is) ? '' : say(step.than)}`.trim() : 'Choose what to look at';
        if (step.kind === 'for_each') return step.list ? say(step.list) : 'Choose the list';
        if (step.kind === 'system') {
            const system = systems.find((s) => s.capability === step.capability);
            return system ? system.about || step.capability : step.capability || 'Choose what to ask for';
        }
        return say(step.instructions || step.question) || (step.kind === 'ask' ? 'Say what it should do' : step.kind === 'documents' ? 'Say what to look for' : step.kind);
    }

    const api = { about, form, plain, result, start };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.WorkflowStep = api;
}(typeof window === 'undefined' ? this : window));
