// =============================================================================
// FILE: launcher/test-e2e/workflows-stand-in.js
// PURPOSE:
//   Stands in for the Coordinator's /studio/workflows (#977) in the tests of the
//   page: it keeps workflows with their versions, and does runs one step at a time
//   when the test says so.
//
//     const server = require('./workflows-stand-in')(EVIL);
//     server.answer('GET', '/studio/workflows/steps', body)    // [data, status]
//     server.go(3)                                             // the runs go on
//
//   The kinds of steps and the examples are the server's own: the file is checked
//   by src/core/tests/test_workflow_format.py. EVIL is put into every name that
//   another person could have written.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { walk } = require('../workflow-outline');

const WORKFLOWS = path.join(__dirname, '..', '..', 'src', 'core', 'tests', 'workflows');
const read = (name) => JSON.parse(fs.readFileSync(path.join(WORKFLOWS, name), 'utf8'));
const id = (kind, n) => `${kind}_${String(n).padStart(26, '0')}`;
const AT = '2027-01-02T09:30:00Z';

module.exports = (evil = '', filled = false) => {
    const known = read('steps.json');
    const systems = [{ capability: 'crm.leads.search', about: 'Leads and opportunities', titles: [`Our CRM ${evil}`], takes: { text: 'str', stage: 'str', open_only: 'bool' }, returns: ['name', 'stage', 'amount'] }];
    const kept = []; // { assistant_id, owner_name, mine, shared, in_use, versions: [{ name, about, workflow }] }
    const runs = [];
    const asked = [];

    const inner = (w, version) => ({
        assistant_id: w.assistant_id, ...w.versions[version - 1], version, latest: w.versions.length, in_use: w.in_use, shared: w.shared, mine: w.mine, owner_name: w.owner_name, made_at: AT, here: true,
    });
    const add = (definition, more = {}) => {
        kept.push({ assistant_id: id('ast', kept.length + 1), owner_name: 'Ada', mine: true, shared: 'private', in_use: 1, versions: [definition], ...more });
        return kept.at(-1);
    };

    /** What the server would refuse, as far as the tests come across it. */
    function wrong(workflow) {
        let found = null;
        walk(workflow.steps, (s) => {
            const kind = known.kinds.find((k) => k.kind === s.kind);
            const missing = kind && kind.fields.find((f) => f.needed && !s[f.name]);
            if (missing && !found) found = { step: s.id, message: `step '${s.id}': ${missing.name} is missing` };
        });
        return found;
    }

    const GAVE = { ask: `Dear Ada, here it is. ${evil}`, documents: [{ name: 'prices.pdf', page: 2, text: 'A chair costs 40.' }, { name: 'terms.pdf', page: 1, text: 'Delivery is free.' }], system: [{ name: `Mill ${evil}`, stage: 'new', amount: 1200 }] };
    /** One step further: the running one is done, and the next one begins. Yes is taken, and a loop goes round twice. */
    function forward(run) {
        const now = run.steps.find((s) => s.state === 'running' && s.kind !== 'if' && s.kind !== 'for_each');
        if (now) {
            now.state = 'done';
            now.result = GAVE[now.kind] || null;
            delete now.why;
        }
        const next = run.todo.shift();
        if (next) {
            for (const s of run.steps) if (s.state === 'running' && !next.within.includes(s.step)) s.state = 'done';
            run.steps.push({ step: next.step.id, kind: next.step.kind, place: next.place, state: 'running', result: null, why: { if: 'yes', for_each: '1 of 2' }[next.step.kind] || null });
            run.state = 'running';
        } else {
            for (const s of run.steps) s.state = 'done';
            run.state = 'done';
        }
    }
    function plan(steps, rounds = '', within = []) {
        return steps.flatMap((step) => {
            const inside = step.kind === 'for_each' ? [0, 1].flatMap((i) => plan(step.steps, `${rounds}/${i}`, [...within, step.id])) : step.kind === 'if' ? plan(step.steps, rounds, [...within, step.id]) : [];
            return [{ step, place: `${step.id}${rounds}`, within }, ...inside];
        });
    }

    function answer(method, address, body, workspace) {
        const url = new URL(address, 'http://x');
        const where = url.pathname;
        const data = typeof body === 'string' && body ? JSON.parse(body) : body;
        if (method !== 'GET' && !where.endsWith('/check')) asked.push([method, where, data, workspace]);
        if (where === '/identity/me') return [{ principal_id: 'prn_1', default_workspace_id: id('wsp', 1), workspace_names: { [id('wsp', 1)]: 'Service', [id('wsp', 2)]: `Sales ${evil}` } }];
        if (where === '/v1/models') return [{ data: [{ id: 'gemma-4-12b' }, { id: 'qwen3-8b' }] }];
        if (where === '/studio/assistants') return [{ assistants: [{ assistant_id: id('ast', 99), name: `Tone ${evil}` }], next: null }];
        if (where === '/studio/workflows/steps') return [{ ...known, systems }];
        if (where === '/studio/workflows/check') {
            const no = wrong(data.workflow);
            return [no ? { right: false, ...no } : { right: true, step: '', message: '' }];
        }
        if (where === '/studio/workflows' && method === 'GET') return [{ workflows: kept.map((w) => inner(w, w.in_use)).map(({ workflow: _, ...card }) => card).reverse(), next: null }];
        if (where === '/studio/workflows') {
            const no = wrong(data.workflow);
            if (no) return [{ detail: no.message }, 422];
            const { shared, ...definition } = data;
            return [{ assistant_id: add(definition, { shared }).assistant_id, version: 1 }, 201];
        }
        const one = kept.find((w) => where.split('/').includes(w.assistant_id));
        if (one && where.endsWith('/sharing')) { one.shared = data.shared; return [{}]; }
        if (one && where.endsWith('/versions')) return [{ versions: one.versions.map((_, n) => ({ version: n + 1, made_at: AT, counts: n + 1 === one.in_use })).reverse() }];
        if (one && where.endsWith('/publish')) { one.in_use = data.version; return [{}]; }
        if (one && where.endsWith('/runs')) {
            const { workflow } = one.versions[(data.version || one.in_use) - 1];
            runs.unshift({ run_id: id('wfr', runs.length + 1), assistant_id: one.assistant_id, version: data.version || one.in_use, state: 'queued', why: null, why_step: null, begun_at: AT, given: data.input, steps: [], todo: plan(workflow.steps) });
            return [{ run_id: runs[0].run_id }, 202];
        }
        if (one && method === 'DELETE') { kept.splice(kept.indexOf(one), 1); return [{}]; }
        if (one && method === 'PUT') {
            const { version, ...definition } = data;
            const no = wrong(data.workflow);
            if (no) return [{ detail: no.message }, 422];
            if (version !== one.versions.length) return [{ detail: 'somebody changed it in the meantime' }, 409];
            one.versions.push(definition);
            return [{ assistant_id: one.assistant_id, version: one.versions.length, in_use: one.in_use }];
        }
        if (one) return [inner(one, Number(url.searchParams.get('version')) || one.in_use)];
        if (where === '/studio/workflow-runs') return [{ runs: runs.map(({ steps: _, todo: __, ...r }) => r), next: null }];
        const run = runs.find((r) => where.split('/').includes(r.run_id));
        if (run && where.endsWith('/stop')) { run.state = 'stopped'; for (const s of run.steps) if (s.state === 'running') s.state = 'stopped'; return [{}]; }
        if (run) return [(({ todo: _, ...r }) => JSON.parse(JSON.stringify(r)))(run)];
        return [{ detail: 'Not Found' }, 404];
    }

    if (filled) {
        add({ name: 'Letters to our leads', about: 'Writes a friendly letter to everybody who asked for an offer this week.', workflow: read('format-1.json') });
        add({ name: `Monthly report ${evil}`, about: 'Sums up the month for the board.', workflow: known.examples[1].workflow }, { mine: false, shared: 'workspace', owner_name: `Grace ${evil}` });
        answer('POST', `/studio/workflows/${kept[0].assistant_id}/runs`, { input: {} });
        asked.length = 0;
    }
    return { answer, add, asked, kept, runs, go: (steps = 1) => { for (let n = 0; n < steps; n += 1) runs.filter((r) => ['queued', 'running'].includes(r.state)).forEach(forward); } };
};
