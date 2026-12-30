// =============================================================================
// FILE: launcher/text-changes.js
// PURPOSE:
//   What is different between two texts, line by line, for a person who has
//   to say yes or no to a change (#645, page/questions.js).
//
//   Nothing is ever left out: every line that goes or comes is shown, and
//   between them stands how many lines stay as they are. A letter that a
//   screen doesn't show, or that turns the order of others round, is written
//   out by its number, so what is read is what would be written.
//
//   index.html loads it as a plain script (TextChanges); the tests load it
//   through module.exports.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    const AROUND = 2; // lines before and after a change
    const MOST = 4_000_000; // comparisons; above it the whole middle is shown as gone and new

    /** Letters without a shape of their own, written out: ⟦U+202E⟧. */
    const reveal = (text) => String(text).replace(/[\p{Cc}\p{Cf}\p{Co}\p{Cn}\p{Cs}\p{Zl}\p{Zp}]/gu,
        (c) => (c === '\n' || c === '\t' ? c : `⟦U+${c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}⟧`));

    /** The same for a name, which has only one line. */
    const revealName = (text) => reveal(text).replace(/[\n\t]/g, (c) => (c === '\n' ? '⟦U+000A⟧' : '⟦U+0009⟧'));

    const lines = (text) => (text === '' ? [] : text.split('\n'));

    /**
     * The pieces, in order: { kind, lines } with the kind 'same', 'gone' or
     * 'new', or { kind: 'skip', count } for lines that stay as they are.
     */
    function changes(before, after) {
        const a = lines(before);
        const b = lines(after);
        let from = 0;
        while (from < a.length && from < b.length && a[from] === b[from]) from++;
        let endA = a.length;
        let endB = b.length;
        while (endA > from && endB > from && a[endA - 1] === b[endB - 1]) { endA--; endB--; }

        const all = [];
        const add = (kind, line) => {
            const last = all.at(-1);
            if (last && last.kind === kind) last.lines.push(line); else all.push({ kind, lines: [line] });
        };
        for (let i = 0; i < from; i++) add('same', a[i]);
        middle(a.slice(from, endA), b.slice(from, endB), add);
        for (let i = endA; i < a.length; i++) add('same', a[i]);
        return all.flatMap((piece, i) => shorten(piece, i === 0, i === all.length - 1));
    }

    /** The longest row of lines that both have stays; the others go or come. */
    function middle(a, b, add) {
        const wide = b.length + 1;
        if (!a.length || !b.length || a.length * b.length > MOST) {
            for (const line of a) add('gone', line);
            for (const line of b) add('new', line);
            return;
        }
        const longest = new Uint32Array((a.length + 1) * wide);
        for (let i = a.length - 1; i >= 0; i--) {
            for (let j = b.length - 1; j >= 0; j--) {
                longest[i * wide + j] = a[i] === b[j] ? longest[(i + 1) * wide + j + 1] + 1 : Math.max(longest[(i + 1) * wide + j], longest[i * wide + j + 1]);
            }
        }
        let i = 0;
        let j = 0;
        while (i < a.length || j < b.length) {
            if (i < a.length && j < b.length && a[i] === b[j]) { add('same', a[i]); i++; j++; } else if (j === b.length || (i < a.length && longest[(i + 1) * wide + j] >= longest[i * wide + j + 1])) add('gone', a[i++]);
            else add('new', b[j++]);
        }
    }

    /** Of many lines that stay, only those beside a change are shown. */
    function shorten(piece, first, last) {
        if (piece.kind !== 'same') return [piece];
        const head = first ? 0 : AROUND;
        const tail = last ? 0 : AROUND;
        const count = piece.lines.length - head - tail;
        if (count < 2) return [piece];
        return [head && { kind: 'same', lines: piece.lines.slice(0, head) }, { kind: 'skip', count }, tail && { kind: 'same', lines: piece.lines.slice(-tail) }].filter(Boolean);
    }

    const api = { changes, reveal, revealName };
    root.TextChanges = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
