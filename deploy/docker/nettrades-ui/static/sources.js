// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/sources.js
// PURPOSE:
//   Where an answer from the documents of a workspace comes from (#281), or one
//   from the web (#283), whose sources have an address instead of a file. The
//   Coordinator (src/core/grounding.py) numbers the passages that it gave the
//   model, and the model writes those numbers after what it says: [1].
//
//     Sources.number(content, sources)   makes the numbers in an answer
//                                        buttons that open their passage
//     Sources.list(sources, workspace, searched)   the passages below the
//                                        answer. searched: the words that were
//                                        sent to a search of the web
//
//   A number that has no passage stays as it is: a model can invent one, and
//   then nothing pretends to be behind it. The page says too that a person
//   should check.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const NUMBER = /\[(\d{1,2})\]/g;

    /** Opens the passage with this number, below the same answer. */
    function open(button, number) {
        const passage = button.closest('.message')?.querySelector(`.sources [data-number="${number}"]`);
        if (!passage) return;
        passage.open = true;
        passage.scrollIntoView({ block: 'nearest' });
        passage.querySelector('summary').focus();
        passage.classList.add('source-found');
        setTimeout(() => passage.classList.remove('source-found'), 1500);
    }

    /** Not in code, where [1] is a place in a list, and not in a link. */
    function number(content, sources) {
        const names = new Map(sources.map((s) => [String(s.number), s.name]));
        content.normalize(); // markdown.js leaves "[", "1" and "]" as texts of their own
        const walker = document.createTreeWalker(content, NodeFilter.SHOW_TEXT);
        const texts = [];
        while (walker.nextNode()) if (!walker.currentNode.parentElement.closest('code, pre, a, button')) texts.push(walker.currentNode);
        for (const text of texts) {
            const parts = [];
            let from = 0;
            for (const m of text.data.matchAll(NUMBER)) {
                if (!names.has(m[1])) continue;
                parts.push(text.data.slice(from, m.index), h('button', {
                    type: 'button', class: 'source-number', title: names.get(m[1]), 'aria-label': `Source ${m[1]}: ${names.get(m[1])}`, click: (e) => open(e.target, m[1]),
                }, m[0]));
                from = m.index + m[0].length;
            }
            if (parts.length) text.replaceWith(...parts, text.data.slice(from));
        }
    }

    /** Pages of the web. Nothing of them loads here: a page opens when a person clicks its address, which is shown in full. */
    function ofTheWeb(sources, searched) {
        const open = (s) => /^https?:\/\//.test(s.address) && h('a', { href: s.address, target: '_blank', rel: 'noopener noreferrer nofollow' }, s.address);
        return h('div', { class: 'sources' },
            h('h4', {}, `Searched the web for “${searched}”. ${sources.length ? 'Check what matters.' : 'Nothing was found.'}`),
            sources.map((s) => h('details', { 'data-number': s.number },
                h('summary', {}, `[${s.number}] ${s.name}`),
                s.text && h('blockquote', {}, s.text),
                open(s),
                s.read_at && h('small', {}, ` Found on ${new Date(s.read_at).toLocaleString()}`))));
    }

    function list(sources, workspace, searched) {
        if (searched) return ofTheWeb(sources, searched);
        if (!sources.length) return h('div', { class: 'sources' }, 'No passage of the documents has to do with this question.');
        const file = (s) => `/ui/documents/content/${encodeURIComponent(s.file_id)}${workspace ? `?workspace=${encodeURIComponent(workspace)}` : ''}`;
        return h('div', { class: 'sources' },
            h('h4', {}, 'Passages that were found. Check what matters.'),
            sources.map((s) => h('details', { 'data-number': s.number },
                h('summary', {}, `[${s.number}] `, [s.name, s.page && `page ${s.page}`, s.heading].filter(Boolean).join(', ')),
                s.text && h('blockquote', {}, s.text),
                h('a', { href: file(s), download: '' }, 'Open the document'))));
    }

    root.Sources = Object.freeze({ number, list });
}(window));
