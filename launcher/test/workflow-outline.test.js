// =============================================================================
// FILE: launcher/test/workflow-outline.test.js
// PURPOSE:
//   What the workflow editor does with a workflow (workflow-outline.js, #977),
//   without a page: moving and copying steps, which values a step can use, undo,
//   and where the cards of the picture go. The page is in
//   test-e2e/web-workflows.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const outline = require('../workflow-outline');

// The same file as in the server's tests: a system, an "if", a loop, documents.
const REAL = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'src', 'core', 'tests', 'workflows', 'format-1.json'), 'utf8'));
const ask = (id, more = {}) => ({ id, kind: 'ask', v: 1, title: id.toUpperCase(), instructions: 'Hi', ...more });
const flow = (...steps) => ({ format: 1, asks: [{ name: 'question', label: 'Your question' }], steps });
const loop = (id, steps, more = {}) => ({ id, kind: 'for_each', v: 1, title: id.toUpperCase(), steps, ...more });
const fork = (id, steps, otherwise) => ({ id, kind: 'if', v: 1, title: id.toUpperCase(), steps, otherwise });
const order = (workflow) => { const all = []; outline.walk(workflow.steps, (s) => all.push(s.id)); return all.join(' '); };

test('a step goes before, after and into others, and nothing that was there changes', () => {
    const was = flow(ask('a'), ask('b'), loop('l', [ask('c')]));
    const kept = JSON.stringify(was);
    const moved = (id, parent, key, at) => order(outline.move(was, id, { parent, key, at }));
    assert.strictEqual(moved('a', null, 'steps', 2), 'b a l c'); // the place counts before it is taken out
    assert.strictEqual(moved('b', null, 'steps', 0), 'b a l c');
    assert.strictEqual(moved('a', 'l', 'steps', 1), 'b l c a');
    assert.strictEqual(moved('c', null, 'steps', 0), 'c a b l');
    assert.strictEqual(JSON.stringify(was), kept);
});

test('a step stays where it is, and never goes into itself', () => {
    const was = flow(loop('l', [loop('m', [ask('a')])]));
    for (const to of [{ parent: null, key: 'steps', at: 0 }, { parent: null, key: 'steps', at: 1 }, { parent: 'l', key: 'steps', at: 0 }, { parent: 'm', key: 'steps', at: 1 }]) {
        assert.strictEqual(outline.move(was, 'l', to), was);
    }
});

test('an "if" without steps on one side gets them', () => {
    const bare = { id: 'i', kind: 'if', v: 1, title: 'If', value: '{{input.question}}', is: 'not_empty' };
    const now = outline.add(flow(bare), { parent: 'i', key: 'otherwise', at: 0 }, ask('no'));
    assert.deepStrictEqual(now.steps[0].otherwise.map((s) => s.id), ['no']);
});

test('a copy has names of its own, and its steps mean each other', () => {
    const was = flow(loop('l', [ask('a', { instructions: '{{input.question}}' }), ask('b', { instructions: 'Use {{a}} and {{a.topic}} and {{item.name}}' })]));
    const copy = outline.twin(was, was.steps[0]);
    assert.deepStrictEqual([copy.id, ...copy.steps.map((s) => s.id)], ['l_2', 'a_2', 'b_2']);
    assert.strictEqual(copy.steps[1].instructions, 'Use {{a_2}} and {{a_2.topic}} and {{item.name}}');
    assert.strictEqual(copy.steps[0].instructions, '{{input.question}}');
    const both = outline.add(was, { parent: null, key: 'steps', at: 1 }, copy);
    assert.strictEqual(outline.twin(both, was.steps[0]).id, 'l_3');
});

test('a step can use what came before it, and the entry of its loop', () => {
    const paths = (workflow, id, fields) => outline.values(workflow, id, fields).map((v) => v.path);
    const was = flow(
        ask('sorted', { gives: { fields: { topic: '' }, list: false } }),
        { id: 'found', kind: 'system', v: 1, title: 'Found', capability: 'x' },
        loop('each', [ask('first'), ask('second')], { list: '{{found}}' }),
        ask('last'),
    );
    assert.deepStrictEqual(paths(was, 'sorted'), ['input.question']);
    assert.deepStrictEqual(paths(was, 'second', (s) => (s.id === 'found' ? ['name'] : [])),
        ['input.question', 'sorted', 'sorted.topic', 'found', 'found.count', 'first', 'item', 'item.name']);
    // After the loop, what it gave; not the steps inside it.
    assert.deepStrictEqual(paths(was, 'last'), ['input.question', 'sorted', 'sorted.topic', 'found', 'found.count', 'each', 'each.count']);
    assert.deepStrictEqual(outline.values(was, 'last').filter((v) => v.list).map((v) => v.path), ['found', 'each']);
});

test('one way of an "if" cannot use what the other way gave', () => {
    const was = flow(fork('i', [ask('yes')], [ask('no'), ask('after')]));
    assert.deepStrictEqual(outline.values(was, 'after').map((v) => v.path), ['input.question', 'no']);
});

test('a text says what it refers to', () => {
    const was = flow(ask('a', { title: 'Sort it' }), ask('b'));
    assert.strictEqual(outline.readable(was, 'To {{input.question}}: {{ a.topic }}, {{a.count}}, {{item.name}}, {{gone}}'),
        'To ‹Your question›: ‹Sort it: topic›, ‹Sort it: how many›, ‹this entry: name›, ‹gone›');
});

test('undo takes back a sentence, not a letter', () => {
    const history = new outline.History('');
    for (const typed of ['H', 'He', 'Hey']) history.put(typed, 'a instructions');
    history.put('moved');
    assert.strictEqual(history.undo(), 'Hey');
    assert.strictEqual(history.undo(), '');
    assert.strictEqual(history.undo(), '');
    assert.strictEqual(history.redo(), 'Hey');
    history.put('else', 'b');
    assert.strictEqual(history.redo(), 'else'); // another change ends what could be done again
});

// ---- The picture ------------------------------------------------------------
const touch = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/** No card lies on another, a loop holds its own, and all of it is in the picture. */
function isTidy(workflow) {
    const plan = outline.layout(workflow);
    const box = new Map(plan.cards.map((c) => [c.step.id, c]));
    const around = {};
    outline.walk(workflow.steps, (s, _, parents) => { around[s.id] = parents.filter((p) => p.kind !== 'if').map((p) => p.id); });
    for (const a of plan.cards) {
        assert.ok(a.x >= 0 && a.y >= 0 && a.x + a.w <= plan.w && a.y + a.h <= plan.h, `${a.step.id} is outside`);
        for (const b of plan.cards) {
            if (a === b) continue;
            if (around[b.step.id].includes(a.step.id)) assert.ok(b.x > a.x && b.y > a.y && b.x + b.w < a.x + a.w && b.y + b.h < a.y + a.h, `${b.step.id} leaves ${a.step.id}`);
            else if (!around[a.step.id].includes(b.step.id)) assert.ok(!touch(a, b), `${a.step.id} lies on ${b.step.id}`);
        }
    }
    assert.strictEqual(box.size, order(workflow).split(' ').length);
    return plan;
}

test('the cards never lie on each other', () => {
    isTidy(REAL);
    isTidy(flow(fork('i', [loop('l', [fork('j', [ask('a'), ask('b')], [loop('m', [ask('c')])])])], [ask('d'), fork('k', [ask('e')], [ask('f')])]), ask('g')));
    isTidy(flow(fork('i', [], []), loop('l', [])));
});

test('every place that a step can go to has one +', () => {
    const was = flow(fork('i', [ask('a')], []), loop('l', [ask('b')]));
    const places = outline.layout(was).lines.filter((l) => l.place).map(({ place: { parent, key, at } }) => `${parent}.${key}.${at}`);
    assert.deepStrictEqual(places.sort(), ['i.otherwise.0', 'i.steps.0', 'i.steps.1', 'l.steps.0', 'l.steps.1', 'null.steps.0', 'null.steps.1', 'null.steps.2']);
    assert.strictEqual(outline.layout(flow()).lines.filter((l) => l.place).length, 1);
});

test('a kind of step that this page does not know is kept and drawn', () => {
    const was = flow({ id: 'x', kind: 'from_the_future', v: 3, title: 'New', strange: { a: 1 }, steps: [ask('a')] }, ask('b'));
    isTidy(was);
    assert.deepStrictEqual(outline.change(was, ask('b', { title: 'B2' })).steps[0], was.steps[0]);
});

test('as many steps as the server allows are laid out at once', () => {
    let deep = [ask('a')];
    for (let n = 0; n < 4; n += 1) deep = [loop(`l${n}`, deep)];
    const plan = isTidy(flow(...deep, ...Array.from({ length: 95 }, (_, n) => ask(`s${n}`))));
    assert.strictEqual(plan.cards.length, 100);
});
