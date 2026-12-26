// =============================================================================
// FILE: launcher/test/model-rule.test.js
// PURPOSE:
//   "Which model answers?" (model-rule.js): what the panel shows from the
//   Coordinator's answers, the rule it makes of what an administrator filled
//   in, and the sentences that say what a rule does. How the panel looks and
//   works is tested on the real pages: test-e2e/model-rule.js (the Launcher)
//   and test-e2e/web-pages.js (the admin console).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { CHOICES, OPEN, brief, choiceNow, explain, foretell, understood, viewOf, formOf, ruleOf } = require('../model-rule');

const ROUTER = { auto_models: [{ model: 'big', images: true, tools: true, context_tokens: null }, { model: 'small', images: false, tools: true, context_tokens: 8192 }] };
const EMPTY = { auto_models: [] };
const rule = (over = {}) => ({ ...OPEN, ...over });
const FIXED = rule({ choice: 'fixed', models: ['acme@v3'], default_model: 'acme@v3', other_models: 'use_default', temperature: 0, seed: 1 });
const LISTED = rule({ choice: 'listed', models: ['big', 'small'], default_model: 'small' });
const about = { list: ['big', 'small'], usual: 'usual-model' };
const NODES = { engine: 'NODEs', kind: 'local', models: ['small'], usable: true, why_not: null };
const CLUSTER = { engine: 'RPC cluster', kind: 'cluster', name: 'office', models: ['acme@v3'], usable: true, why_not: null };
const ALPHA = { engine: 'alpha', kind: 'vllm', models: ['big'], usable: true, why_not: null };
const words = (r, a = about) => explain(r, a).join('\n');

test('four choices, the strictest first', () => {
    assert.deepStrictEqual(CHOICES.map((c) => c.value), ['fixed', 'listed', 'auto', 'any']);
    assert.ok(CHOICES.every((c) => c.name && c.icon && c.about));
});

test('looking at a rule changes nothing: a form gives back the rule it started from', () => {
    for (const r of [OPEN, FIXED, LISTED, rule({ choice: 'any', default_model: 'big' }), rule({ default_model: 'auto' }),
        rule({ ...LISTED, default_model: 'auto', other_models: 'use_default' }), rule({ choice: 'auto', default_model: 'auto' }), rule({ temperature: 0.3, seed: 0 })]) {
        assert.deepStrictEqual(ruleOf(formOf(r, ROUTER)), { rule: r, problem: '' }, JSON.stringify(r));
    }
});

test('each card keeps its own settings while an administrator looks at another', () => {
    const form = formOf(LISTED, ROUTER);
    form.choice = 'fixed';
    form.model = 'acme@v3';
    assert.deepStrictEqual(ruleOf(form).rule, rule({ choice: 'fixed', models: ['acme@v3'], default_model: 'acme@v3' }));
    form.choice = 'listed';
    assert.deepStrictEqual(ruleOf(form).rule, LISTED);
    // Who may choose any model has no "other" model.
    form.others = 'use_default';
    form.choice = 'any';
    assert.strictEqual(ruleOf(form).rule.other_models, 'refuse');
});

test('what is missing or wrong is said before anything is sent', () => {
    const problem = (over) => ruleOf({ ...formOf(OPEN, ROUTER), ...over }).problem;
    assert.strictEqual(problem({}), '');
    assert.strictEqual(problem({ choice: 'fixed' }), 'Choose the model.');
    assert.strictEqual(problem({ choice: 'listed' }), 'Tick at least one model.');
    for (const temperature of ['2.1', '-1', 'warm']) assert.match(problem({ temperature }), /from 0 to 2/, temperature);
    for (const seed of ['-1', '1.5', '2147483648', 'x']) assert.match(problem({ seed }), /whole number/, seed);
    assert.strictEqual(problem({ temperature: ' 0 ', seed: '2147483647' }), '');
});

test("everyone's rule first, then the workspaces by name, each with the rule that counts there", () => {
    const own = { ...FIXED, workspace_id: 'wsp_B', name: 'Research', not_served_now: ['acme@v3'], changed_by_name: 'Ada', changed_at: '2026-12-25T10:00:00+00:00' };
    const v = viewOf({
        version: 7, organisation: { ...LISTED, not_served_now: [], changed_by_name: '', changed_at: null }, workspaces: [own],
        workspaces_without_a_rule: [{ workspace_id: 'wsp_A', name: 'Default' }], served_models: ['big'], installation_default: null,
    }, ROUTER);
    assert.deepStrictEqual(v.scopes.map((s) => [s.id, s.name, s.own, brief(s.rule)]), [
        ['organisation', 'Everyone', true, 'people choose from big and small'],
        ['wsp_A', 'Default', false, 'people choose from big and small'],
        ['wsp_B', 'Research', true, 'always acme@v3'],
    ]);
    assert.deepStrictEqual(v.scopes[2].idle, ['acme@v3']);
    assert.deepStrictEqual([v.version, v.usual, v.from, v.served, v.engines], [7, '', '', ['big'], []]);
    const engines = { engines: [NODES], kinds: { local: { name: 'llama.cpp' } } };
    const more = viewOf({ version: 7, organisation: OPEN, workspaces: [], workspaces_without_a_rule: [], served_models: [], installation_default: 'big', installation_default_from: 'cluster' }, ROUTER, engines);
    assert.deepStrictEqual([more.usual, more.from, more.engines, more.kinds], ['big', 'cluster', engines.engines, engines.kinds]);
});

test('one model for everything: said so, with what happens to other names', () => {
    assert.match(words(FIXED), /^Every answer comes from acme@v3\. When its engine fails, only another engine with the same model takes over\.$/m);
    assert.match(words(FIXED), /names another model, acme@v3 answers instead, and the answer says which model wrote it/);
    assert.match(words(FIXED), /written with temperature 0 and seed 1, whatever the request says/);
    const strict = words(rule({ ...FIXED, other_models: 'refuse', temperature: null, seed: null }));
    assert.match(strict, /A request for another model is refused\. The message says what to ask for\./);
    assert.doesNotMatch(strict, /temperature|instead/);
});

test('a list, and what answers when a request names no model', () => {
    assert.match(words(LISTED), /^People and applications choose from big and small\.\nWhen a request names no model, small answers\.\nA request for another model is refused/);
    assert.match(words(OPEN), /^People and applications choose any model that runs\.\nWhen a request names no model, usual-model answers\.$/);
});

test('a request that names no model: what answers it, and why', () => {
    const usual = (a) => words(OPEN, { list: [], ...a }).split('\n').at(-1).replace('When a request names no model, ', '');
    assert.strictEqual(usual({ usual: 'acme@v3', from: 'cluster', engines: [NODES, CLUSTER] }), 'acme@v3 answers: the RPC cluster runs it for everyone.');
    assert.strictEqual(usual({ usual: 'big', from: 'setting', engines: [NODES, ALPHA] }), 'big answers: the installation is set up like this (NETTRADES_DEFAULT_MODEL).');
    assert.strictEqual(usual({ usual: '', from: 'nodes', engines: [NODES] }), 'small answers: the NODEs have it loaded.');
    // Which model they have isn't known yet, or they have several.
    assert.strictEqual(usual({ usual: '', from: 'nodes', engines: [{ ...NODES, models: null }] }), 'the model that the NODEs have loaded answers.');
    assert.strictEqual(usual({ usual: '' }), 'the model that the NODEs have loaded answers.');
    assert.strictEqual(words(rule({ default_model: 'big' }), { ...about, from: 'cluster' }).split('\n')[1], 'When a request names no model, big answers.');
});

test('while the only engine of a model is away', () => {
    const engines = [NODES, CLUSTER, ALPHA];
    const none = /^Only the RPC cluster runs it\. While one of its computers is missing, or the model is being loaded, nobody gets an answer, and people are told to ask again in half a minute\.$/m;
    assert.match(words(FIXED, { ...about, engines }), none);
    assert.match(words(rule({ ...FIXED, models: ['big'], default_model: 'big' }), { ...about, engines }), /^Only alpha runs it\. When that one fails, nobody gets an answer until it is back\.$/m);
    // A second engine with the same model takes over.
    const two = words(FIXED, { ...about, engines: [...engines, { ...ALPHA, engine: 'beta', models: ['acme@v3'] }] });
    assert.match(two, /only another engine with the same model takes over: it runs on the RPC cluster and beta\.$/m);
    assert.doesNotMatch(two, /Only the/);
    // Nothing runs it yet: that is said elsewhere.
    assert.doesNotMatch(words(FIXED, { ...about, engines: [NODES] }), /Only/);
    const auto = rule({ choice: 'auto', default_model: 'auto' });
    assert.match(words(auto, { list: ['acme@v3'], usual: '', engines }), /^Only the RPC cluster runs it\..* A model of another engine on the list keeps work going\.$/m);
    assert.doesNotMatch(words(auto, { list: ['acme@v3', 'small'], usual: '', engines }), /Only/);
    assert.match(words(rule({ choice: 'listed', models: ['acme@v3'], default_model: 'acme@v3' }), { ...about, engines }), none);
    assert.doesNotMatch(words(LISTED, { ...about, engines }), /Only/);
});

test('what there is to choose from', () => {
    assert.match(choiceNow([]), /^No model runs here now/);
    assert.strictEqual(choiceNow(['acme@v3']), 'One model runs here: acme@v3. For a choice, another engine has to run a second one.');
    assert.match(choiceNow(['a', 'b', 'c']), /^3 models run here\. No engine loads another one because a request asks for it\.$/);
});

test("the AI Router's choice is said as what it comes down to", () => {
    const auto = rule({ choice: 'auto', default_model: 'auto', other_models: 'use_default' });
    assert.match(words(auto), /^For every request the AI Router chooses from big and small\.\nWhen a request names another model, the AI Router's choice answers instead/);
    assert.match(words(auto, { ...about, list: ['big'] }), /^For every request big answers: it is the only one on the AI Router's list\./);
    assert.match(words(auto, { list: [], usual: 'usual-model' }), /^For every request usual-model answers, because nothing is on the AI Router's list\./);
    // Under a list of the administrator, only the models on both.
    const both = rule({ ...LISTED, default_model: 'auto' });
    assert.match(words(both, { ...about, list: ['small', 'other'] }), /names no model, small answers: it is the only one/);
    assert.match(words(both, { ...about, list: ['other'] }), /names no model, big answers, because none of your models is on the AI Router's list\./);
});

test('the preview in words: who answers, who takes over, who is not asked', () => {
    const place = (engine, model, over) => ({ engine, model, tried: true, first_token_ms: null, ...over });
    const lines = foretell({
        order: [place('NODEs', 'big', { first_token_ms: 420 }), place('engine-b', 'big'), place('engine-c', 'big', { tried: false })],
        replaced: 'the organisation uses only big', excluded: [{ engine: 'cloud', reason: 'the operational mode is 100% Sovereign AI' }, { engine: 'cloud', reason: 'the operational mode is 100% Sovereign AI' }],
    }, 'gpt-4o');
    assert.deepStrictEqual(lines, [
        'big answers, on the NODEs, probably after 0.4 seconds.',
        "gpt-4o doesn't: the organisation uses only big.",
        'If that fails: big on engine-b.',
        'Not asked: cloud (the operational mode is 100% Sovereign AI).',
    ]);
    assert.deepStrictEqual(foretell({ order: [], excluded: [], refusal: 'Ask for big.' }, 'x'), ['It gets no answer: Ask for big.']);
});

test("the Coordinator's reasons, and what to say without one", () => {
    const of = (status, data, error) => understood({ ok: false, status, data, error });
    assert.deepStrictEqual(of(409, { detail: { code: 'not_served', error: 'nothing serves x' } }), { ok: false, status: 409, code: 'not_served', error: 'nothing serves x' });
    assert.strictEqual(of(502, { detail: 'The Coordinator answered HTTP 401.' }).error, 'The Coordinator answered HTTP 401.');
    assert.strictEqual(of(undefined, undefined, "It can't be reached.").error, "It can't be reached.");
    assert.strictEqual(of(500, null).error, 'the Coordinator answered HTTP 500');
    assert.strictEqual(understood({ ok: true, data: 1 }).data, 1);
});

test('an empty router list needs no special care', () => {
    assert.deepStrictEqual(formOf(OPEN, EMPTY).list, []);
});
