// =============================================================================
// FILE: launcher/test-e2e/rules-stand-in.js
// PURPOSE:
//   Stands in for the Coordinator in the tests of "Which model answers?"
//   (model-rule.js), in the Launcher and in the admin console: it answers like
//   src/core/routes/model_rules.py and routing.py, keeps the rules, and
//   remembers what it was asked. What the real routes do is tested in
//   src/core/tests/test_model_rules.py and test_ai_router.py.
//
//     const c = rulesCoordinator();
//     c.answer('GET', '/model-rules');   // { status: 200, data: {...} }
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const OPEN = { choice: 'any', models: [], default_model: null, other_models: 'refuse', temperature: null, seed: null };
const RESEARCH = 'wsp_01JZZZZZZZZZZZZZZZZZZZZZZ1';
const DEFAULT = 'wsp_01JZZZZZZZZZZZZZZZZZZZZZZ0';

function rulesCoordinator({ person = 'Ada', served = ['acme-assistant@v3', 'big-model', 'quick-model'] } = {}) {
    const asked = [];
    const rules = {}; // by scope: { ...rule, by }
    const changes = [];
    const names = { [DEFAULT]: 'Default', [RESEARCH]: 'Research <i>x</i>' };
    const at = '2026-12-25T10:00:00+00:00';
    let policy = { failover: true, max_attempts: 3, wait_target_ms: 3000, first_token_limit_seconds: 120, auto_models: [] };

    const idle = (rule) => [...new Set([...rule.models, rule.default_model])].filter((m) => m && m !== 'auto' && !served.includes(m));
    const shown = (rule) => ({ ...OPEN, ...rule, by: undefined, not_served_now: idle(rule), changed_by: rule.by ? `service:${rule.by}` : '', changed_by_name: rule.by || '', changed_at: rule.by ? at : null });
    const all = () => ({
        version: changes.length,
        organisation: shown(rules.organisation || OPEN),
        workspaces: Object.keys(names).filter((id) => rules[id]).map((id) => ({ workspace_id: id, name: names[id], ...shown(rules[id]) })),
        workspaces_without_a_rule: Object.keys(names).filter((id) => !rules[id]).map((id) => ({ workspace_id: id, name: names[id] })),
        served_models: [...served].sort(), automatic_models: policy.auto_models.map((e) => e.model), installation_default: 'big-model', installation_default_from: 'setting',
    });
    // One engine for each model: the last one is the NODEs', and the first one the RPC cluster's.
    const [own, big, quick] = served;
    const engines = {
        engines: [
            { engine: 'NODEs', kind: 'local', models: [quick], usable: true, why_not: null },
            { engine: 'RPC cluster', kind: 'cluster', name: 'office <i>1</i>', models: [own], usable: false, why_not: 'it is loading the model', places: null, context_tokens: null, images: false },
            { engine: 'engine-b', kind: 'vllm', models: [big], usable: true, why_not: null },
        ],
        unknown: '',
        kinds: {
            local: { name: 'llama.cpp, one engine on one computer', models: 'one', change: 'It is started again.', limits: ['The model has to fit into the memory of one computer.'] },
            cluster: { name: 'llama.cpp RPC cluster', models: 'one', change: 'Every computer loads its part.', limits: ['It makes a larger model possible, not faster answers.'] },
            vllm: { name: 'vLLM', models: 'one', change: 'It is started again.', limits: [] },
            dynamo: { name: 'NVIDIA Dynamo', models: 'several', change: 'Workers are added.', limits: [] },
        },
    };
    const refuse = (status, code, error) => ({ status, data: { detail: { code, error } } });
    function change(scope, rule, by) {
        changes.unshift({
            scope, workspace_name: names[scope] || '', changed_at: at, changed_by: `service:${by}`, changed_by_name: by,
            previous: rules[scope] ? { ...rules[scope], by: undefined } : null, rule,
        });
        if (rule) rules[scope] = { ...rule, by };
        else delete rules[scope];
    }

    function answer(method, address, body) {
        const { pathname, searchParams } = new URL(address, 'http://x');
        asked.push({ method, path: address, body });
        const scope = pathname.split('/')[2];
        if (pathname === '/router-policy') {
            if (method === 'PUT') policy = JSON.parse(JSON.stringify(body));
            return { status: 200, data: { ...policy, not_served_now: [], changed_by: '', changed_by_name: '', changed_at: null } };
        }
        if (pathname === '/inference/route-preview') {
            const answers = body.rule.choice === 'fixed' ? body.rule.models[0] : 'big-model';
            return { status: 200, data: {
                order: [{ engine: 'NODEs', model: answers, tried: true, first_token_ms: 420 }], excluded: [{ engine: 'engine-b', model: 'x', reason: 'it is resting' }], refusal: null,
                replaced: body.model && body.model !== answers ? `the organisation uses only ${answers}` : null,
            } };
        }
        if (pathname === '/inference/engines') return { status: 200, data: engines };
        if (pathname === '/model-rules/changes') return { status: 200, data: { changes } };
        if (method === 'GET') return { status: 200, data: all() };
        if (searchParams.has('version') && Number(searchParams.get('version')) !== changes.length) return refuse(409, 'changed_meanwhile', 'somebody changed a rule in the meantime');
        if (method === 'PUT' && idle(body).includes(body.default_model) && !searchParams.has('even_if_not_served')) return refuse(409, 'not_served', 'nothing serves it now');
        change(scope, method === 'PUT' ? body : null, person);
        return { status: 200, data: all() };
    }
    return {
        answer, asked: () => asked.slice(),
        /** What was asked to change something: "PUT /model-rules/organisation?version=0". */
        changesAsked: () => asked.filter((a) => a.method !== 'GET' && !a.path.startsWith('/inference/')).map((a) => `${a.method} ${a.path}`),
        /** Another administrator changes a rule at the same time. */
        elsewhere: (scope, rule, by) => change(scope, { ...OPEN, ...rule }, by),
    };
}

module.exports = { rulesCoordinator, OPEN, RESEARCH, DEFAULT };
