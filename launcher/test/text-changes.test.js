// =============================================================================
// FILE: launcher/test/text-changes.test.js
// PURPOSE:
//   What a person sees of a change to a file (#645, text-changes.js): every
//   line that goes or comes, and no letter that hides.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { changes, reveal, revealName } = require('../text-changes');

const short = (before, after) => changes(before, after).map((p) => (p.kind === 'skip' ? `…${p.count}` : `${{ same: ' ', gone: '-', new: '+' }[p.kind]}${p.lines.join('/')}`));
/** The two texts, put together again from the pieces. */
function again(before, after) {
    const stay = before.split('\n');
    const out = { before: [], after: [] };
    for (const p of changes(before, after)) {
        const lines = p.kind === 'skip' ? stay.slice(out.before.length, out.before.length + p.count) : p.lines;
        if (p.kind !== 'new') out.before.push(...lines);
        if (p.kind !== 'gone') out.after.push(...lines);
    }
    return [out.before.join('\n'), out.after.join('\n')];
}

test('the lines that go and come, with a few around them', () => {
    assert.deepStrictEqual(short('', 'a\nb'), ['+a/b']);
    assert.deepStrictEqual(short('a\nb', ''), ['-a/b']);
    assert.deepStrictEqual(short('', ''), []);
    assert.deepStrictEqual(short('a\nb\nc', 'a\nB\nc'), [' a', '-b', '+B', ' c']);
    assert.deepStrictEqual(short('1\n2\n3\n4\n5\nx\n6\n7\n8\n9\n10', '1\n2\n3\n4\n5\ny\n6\n7\n8\n9\n10'), ['…3', ' 4/5', '-x', '+y', ' 6/7', '…3']);
    assert.deepStrictEqual(short('a\nb\nc\nd', 'b\nc\nx\nd'), ['-a', ' b/c', '+x', ' d']);
});

test('nothing is left out, whatever the texts are', () => {
    let seed = 7;
    const some = (n) => { seed = (seed * 48271) % 2147483647; return seed % n; };
    for (let i = 0; i < 300; i++) {
        const before = Array.from({ length: 1 + some(30) }, () => 'abcd'[some(4)]);
        const after = before.flatMap((line) => [[line], [], [line, 'n'], ['e']][some(8) % 4 === 0 ? some(4) : 0]);
        const pair = [before.join('\n'), after.length ? after.join('\n') : 'x'];
        assert.deepStrictEqual(again(...pair), pair);
    }
});

test('a long text is quick, and still complete', () => {
    const long = (word) => Array.from({ length: 50_000 }, (_, i) => `${word} ${i}`).join('\n');
    const begun = performance.now();
    const pair = [long('a'), long('b')];
    assert.deepStrictEqual(again(...pair), pair);
    assert.ok(performance.now() - begun < 3000);
});

test('a letter that hides is written out', () => {
    assert.strictEqual(reveal('a\u202egnp.exe'), 'a⟦U+202E⟧gnp.exe');
    assert.strictEqual(reveal('x\u200by\r\0\u{E0041}'), 'x⟦U+200B⟧y⟦U+000D⟧⟦U+0000⟧⟦U+E0041⟧');
    assert.strictEqual(reveal('Zoë\t日本\nمرحبا 🎉'), 'Zoë\t日本\nمرحبا 🎉');
    assert.strictEqual(revealName('a\nb'), 'a⟦U+000A⟧b');
});
