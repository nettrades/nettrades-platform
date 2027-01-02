// =============================================================================
// FILE: launcher/markdown.js
// PURPOSE:
//   Shows a model's answer with its formatting: headings, lists, tables,
//   quotes, code, links. Models write Markdown; this reads it and builds the
//   page's elements from it. index.html loads it as a plain script
//   (Markdown); the tests load it through module.exports.
//
//   show(el, text, { onCopy, math })
//     Shows text in el. Called again with a longer text, as while an answer
//     is being written, it only redraws the blocks that changed: what is
//     finished stays in place, so it can be selected and copied meanwhile.
//       onCopy(code, button)   puts a Copy button on each block of code
//       math(el, tex, alone)   draws a formula in el; without it formulas.js
//                              does, and where that isn't loaded, the
//                              formula is shown as written
//   parse(text)
//     The blocks as plain data, each with the text it came from (src).
//
//   Safety. An answer may repeat what a web page or a file told the model
//   to write, so it is never trusted:
//     - every word is set as text. No part of an answer is ever read as
//       HTML, so a tag in an answer is shown, not used;
//     - only http and https addresses become links. A link shows the site it
//       goes to whenever its words don't, and the whole address on hover.
//       The page opens links in the browser (the main process checks them again);
//     - pictures are never fetched: loading one would tell its server
//       something. The description and the address are shown as a link.
//
//   What it reads is CommonMark with GitHub's tables, ~~struck~~ text and
//   task lists, and these differences, each because models write so:
//     - a new line in a paragraph stays a new line;
//     - a line of --- under a sentence is a line, not a heading;
//     - a list that is indented by two spaces under a number is inside it;
//     - bold works next to Chinese and Japanese text, which has no spaces;
//     - HTML, link definitions and footnotes are shown as text.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    const MAX_DEPTH = 12;     // lists and quotes inside each other; deeper is shown as text
    const MAX_MARKS = 1000;   // * _ ~ [ marks read in one paragraph; the rest is text
    const MAX_ADDRESS = 2048; // the longest address that becomes a link, as in external-url.js

    // ─── Lines ───────────────────────────────────────────────────────────────
    // Patterns here are only ever tried at the start of a line, or on one that
    // is already trimmed, so a very long line takes no longer than its length.

    /** The width of the space a line begins with; a tab goes to the next 4. */
    function indentOf(line) {
        let col = 0;
        for (const ch of line) {
            if (ch === ' ') col += 1;
            else if (ch === '\t') col += 4 - (col % 4);
            else break;
        }
        return col;
    }

    /** The line without the first n columns of the space it begins with. */
    function outdent(line, n) {
        let col = 0;
        let i = 0;
        while (col < n && i < line.length && (line[i] === ' ' || line[i] === '\t')) {
            col += line[i] === ' ' ? 1 : 4 - (col % 4);
            i += 1;
        }
        return ' '.repeat(Math.max(0, col - n)) + line.slice(i);
    }

    const isBlank = (line) => line.trim() === '';

    function fenceStart(line) {
        const m = /^[ \t]*(`{3,}|~{3,})(.*)$/.exec(line);
        if (!m || (m[1][0] === '`' && m[2].includes('`'))) return null;
        return { mark: m[1], lang: m[2].trim().split(/\s/, 1)[0], indent: indentOf(line) };
    }

    function fenceEnd(line, mark) {
        const t = line.trim();
        return t.length >= mark.length && t === mark[0].repeat(t.length);
    }

    function headingOf(line) {
        const m = /^ {0,3}(#{1,6})([ \t].*)?$/.exec(line);
        if (!m) return null;
        let text = (m[2] || '').trim();
        let end = text.length;
        while (end > 0 && text[end - 1] === '#') end -= 1;
        if (end === 0) text = '';
        else if (text[end - 1] === ' ' || text[end - 1] === '\t') text = text.slice(0, end).trimEnd();
        return { level: m[1].length, text };
    }

    const isRule = (line) => indentOf(line) < 4 && /^(?:-{3,}|\*{3,}|_{3,})$/.test(line.replace(/[ \t]/g, ''));
    const isQuote = (line) => /^ {0,3}>/.test(line);

    /** The list item a line starts, or null. offset is where its text begins. */
    function itemOf(line) {
        const m = /^([ \t]*)([-*+]|\d{1,9}[.)])([ \t]+|$)/.exec(line);
        if (!m || isRule(line)) return null;
        const indent = indentOf(m[1]);
        const after = indentOf(' '.repeat(indent + m[2].length) + m[3]) - indent - m[2].length;
        const empty = m[0].length === line.length;
        return {
            indent, empty, ordered: m[2].length > 1, number: parseInt(m[2], 10),
            offset: indent + m[2].length + (empty || after > 4 ? 1 : after),
            // The line with its marker taken out, the text still in its place.
            line: ' '.repeat(indent + m[2].length) + m[3] + line.slice(m[0].length),
        };
    }

    /**
     * Follows the lines of a list item or a quote. state.fence: code that is
     * open, so every line up to its end belongs to it. state.text: the line
     * was running text, so the next one may go on with it.
     */
    function follow(state, line) {
        for (let k = 0; k < MAX_DEPTH; k++) {
            const item = isQuote(line) ? { line: line.replace(/^ {0,3}>/, '') } : itemOf(line);
            if (!item) break;
            line = item.empty ? '' : item.line.trimStart();
        }
        const was = state.fence;
        if (!was) state.fence = fenceStart(line);
        else if (fenceEnd(line, was.mark)) state.fence = null;
        state.text = !was && !state.fence && !isBlank(line) && !headingOf(line) && !isRule(line);
        return state;
    }

    /** The cells of a table row; \| is a | inside a cell. */
    function cellsOf(line) {
        const t = line.trim();
        const cells = [''];
        for (let i = t[0] === '|' ? 1 : 0; i < t.length; i++) {
            if (t[i] === '\\' && t[i + 1] === '|') { cells[cells.length - 1] += '|'; i += 1; } else if (t[i] !== '|') cells[cells.length - 1] += t[i];
            else if (i < t.length - 1) cells.push('');
        }
        return cells.map((c) => c.trim());
    }

    /** The alignment of each column, when lines[i] and the next begin a table. */
    function tableAt(lines, i) {
        const under = lines[i + 1];
        if (under === undefined || !lines[i].includes('|') || !/^[ \t]*[|:-]/.test(under) || !under.includes('-')) return null;
        const marks = cellsOf(under);
        if (!marks.every((c) => /^:?-+:?$/.test(c)) || cellsOf(lines[i]).length !== marks.length) return null;
        return marks.map((c) => (c.startsWith(':') ? (c.endsWith(':') ? 'center' : 'left') : (c.endsWith(':') ? 'right' : '')));
    }

    /** A formula that stands alone, from \[ or $$ to its end: { text, end } or null. */
    function formulaAt(lines, i) {
        const first = lines[i].trim();
        const close = first.startsWith('\\[') ? '\\]' : first.startsWith('$$') ? '$$' : null;
        if (!close) return null;
        const body = [first.slice(2)];
        for (let k = i; k < lines.length && !(k > i && isBlank(lines[k])); k++) {
            if (k > i) body.push(lines[k].trim());
            const line = body[body.length - 1];
            if (line.endsWith(close)) {
                body[body.length - 1] = line.slice(0, -2);
                return { text: body.join('\n').trim(), end: k + 1 };
            }
        }
        return null;
    }

    /** Whether a line ends the paragraph before it. */
    function startsBlock(line) {
        const item = itemOf(line);
        return !!(fenceStart(line) || headingOf(line) || isRule(line) || isQuote(line)
            || (item && !item.empty && (!item.ordered || item.number === 1)));
    }

    // ─── Blocks ──────────────────────────────────────────────────────────────

    function readBlocks(lines, depth) {
        const out = [];
        let i = 0;
        const add = (block, end) => {
            out.push(depth === 0 ? { ...block, src: lines.slice(i, end).join('\n') } : block);
            i = end;
        };
        while (i < lines.length) {
            const line = lines[i];
            if (isBlank(line)) { i += 1; continue; }

            const fence = fenceStart(line);
            if (fence) {
                let end = i + 1;
                while (end < lines.length && !fenceEnd(lines[end], fence.mark)) end += 1;
                add({ type: 'code', lang: fence.lang, text: lines.slice(i + 1, end).map((l) => outdent(l, fence.indent)).join('\n') },
                    Math.min(end + 1, lines.length));
                continue;
            }
            const item = itemOf(line);
            if (indentOf(line) >= 4 && !item) {
                let end = i + 1;
                while (end < lines.length && (isBlank(lines[end]) || indentOf(lines[end]) >= 4)) end += 1;
                while (isBlank(lines[end - 1])) end -= 1;
                add({ type: 'code', lang: '', text: lines.slice(i, end).map((l) => outdent(l, 4)).join('\n') }, end);
                continue;
            }
            const heading = headingOf(line);
            if (heading) { add({ type: 'heading', ...heading }, i + 1); continue; }
            if (isRule(line)) { add({ type: 'rule' }, i + 1); continue; }
            const formula = formulaAt(lines, i);
            if (formula) { add({ type: 'math', text: formula.text }, formula.end); continue; }

            if (depth < MAX_DEPTH && isQuote(line)) {
                const body = [];
                const state = {};
                let end = i;
                while (end < lines.length && (isQuote(lines[end]) || (state.text && !isBlank(lines[end]) && !startsBlock(lines[end])))) {
                    body.push(lines[end].replace(/^ {0,3}> ?/, ''));
                    follow(state, lines[end]);
                    end += 1;
                }
                add({ type: 'quote', blocks: readBlocks(body, depth + 1) }, end);
                continue;
            }
            if (depth < MAX_DEPTH && item) {
                const { list, end } = readList(lines, i, item, depth);
                add(list, end);
                continue;
            }
            const align = tableAt(lines, i);
            if (align) {
                let end = i + 2;
                while (end < lines.length && !isBlank(lines[end]) && !startsBlock(lines[end])) end += 1;
                const row = (l) => { const c = cellsOf(l); return align.map((_, k) => c[k] || ''); };
                add({ type: 'table', align, head: row(line), rows: lines.slice(i + 2, end).map(row) }, end);
                continue;
            }
            let end = i + 1;
            while (end < lines.length && !isBlank(lines[end]) && !startsBlock(lines[end]) && !tableAt(lines, end)
                && !formulaAt(lines, end) && !/^ {0,3}=+[ \t]*$/.test(lines[end])) end += 1;
            const text = lines.slice(i, end).map((l) => l.trim()).join('\n');
            if (end < lines.length && /^ {0,3}=+[ \t]*$/.test(lines[end])) add({ type: 'heading', level: 1, text }, end + 1);
            else add({ type: 'paragraph', text }, end);
        }
        return out;
    }

    /** The list that begins at lines[i]: { list, end }. */
    function readList(lines, i, first, depth) {
        const list = { type: 'list', ordered: first.ordered, start: first.number, items: [] };
        let item = first;
        while (item) {
            const body = [outdent(item.line, item.offset)];
            const state = follow({}, body[0]);
            i += 1;
            for (; i < lines.length; i++) {
                const line = lines[i];
                const inner = itemOf(line);
                let mine = outdent(line, item.offset);
                if (!isBlank(line) && !state.fence && indentOf(line) < item.offset) {
                    if (inner && inner.indent >= item.indent + 2) mine = outdent(line, inner.indent);
                    else if (inner || !state.text || startsBlock(line)) break;
                }
                body.push(mine);
                follow(state, mine);
            }
            const task = /^\[([ xX])\][ \t]+(?=\S)/.exec(body[0]);
            if (task) body[0] = (task[1] === ' ' ? '☐ ' : '☑ ') + body[0].slice(task[0].length);
            list.items.push(readBlocks(body, depth + 1));
            const next = i < lines.length ? itemOf(lines[i]) : null;
            item = next && next.ordered === list.ordered && next.indent < item.offset ? next : null;
        }
        return { list, end: i };
    }

    // ─── Text inside a block ─────────────────────────────────────────────────
    // readText gives a list of strings and { type, children | text } objects.

    const ENTITIES = {
        amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: '\u00a0', copy: '©', reg: '®', trade: '™', hellip: '…',
        ndash: '–', mdash: '—', lsquo: '‘', rsquo: '’', ldquo: '“', rdquo: '”', laquo: '«', raquo: '»', times: '×',
        divide: '÷', plusmn: '±', deg: '°', euro: '€', pound: '£', yen: '¥', cent: '¢', middot: '·', bull: '•',
        larr: '←', rarr: '→', uarr: '↑', darr: '↓', le: '≤', ge: '≥', ne: '≠', infin: '∞', micro: 'µ', sect: '§', para: '¶',
    };
    const PUNCTUATION = /[\p{P}\p{S}]/u;
    // Chinese and Japanese, written without spaces: a mark next to one of
    // these counts as standing at the edge of a word.
    const NO_SPACES = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u;

    function readText(text) {
        const parts = [];
        let buf = '';
        let marks = 0;
        const brackets = []; // [ and ![ still open: { at: index in parts, image }
        const flush = () => { if (buf) { parts.push(buf); buf = ''; } };
        const push = (node) => { flush(); parts.push(node); };
        const noEnd = new Set(); // runs of ` with no partner in the rest of the text
        const find = (what, from) => (noEnd.has(what) ? -1 : (() => { const at = text.indexOf(what, from); if (at < 0) noEnd.add(what); return at; })());
        const at = (re, i) => { re.lastIndex = i; return re.exec(text); };

        for (let i = 0; i < text.length;) {
            const ch = text[i];
            if (ch === '\n') {
                buf = buf.trimEnd();
                push({ type: 'br' });
                i += 1;
                continue;
            }
            if (ch === '\\') {
                const close = text[i + 1] === '(' ? '\\)' : text[i + 1] === '[' ? '\\]' : null;
                const end = close ? find(close, i + 2) : -1;
                if (end > 0) { push({ type: 'math', text: text.slice(i + 2, end).trim() }); i = end + 2; continue; }
                if (i + 1 < text.length && /[!-/:-@[-`{-~]/.test(text[i + 1])) { buf += text[i + 1]; i += 2; continue; }
            } else if (ch === '$' && text[i + 1] === '$') {
                const end = find('$$', i + 2);
                if (end > i + 2) { push({ type: 'math', text: text.slice(i + 2, end).trim() }); i = end + 2; continue; }
            } else if (ch === '`') {
                const run = at(/`+/y, i)[0];
                const end = codeEnd(text, i + run.length, run.length, noEnd);
                if (end >= 0) {
                    let code = text.slice(i + run.length, end).replace(/\n/g, ' ');
                    if (code.length > 2 && code[0] === ' ' && code[code.length - 1] === ' ' && code.trim()) code = code.slice(1, -1);
                    push({ type: 'code', text: code });
                    i = end + run.length;
                } else { buf += run; i += run.length; }
                continue;
            } else if (ch === '<') {
                const br = at(/<br ?\/?>/iy, i);
                if (br) { push({ type: 'br' }); i += br[0].length; continue; }
                const auto = at(/<(https?:\/\/[^\s<>]{1,2048})>/iy, i);
                if (auto) { push({ type: 'link', href: auto[1], children: [auto[1]] }); i += auto[0].length; continue; }
            } else if (ch === '&') {
                const m = at(/&(?:#(\d{1,7})|#[xX]([0-9a-fA-F]{1,6})|([a-zA-Z]{2,8}));/y, i);
                const c = m && (m[3] ? (Object.prototype.hasOwnProperty.call(ENTITIES, m[3]) ? ENTITIES[m[3]] : null) : character(m[1] ? Number(m[1]) : parseInt(m[2], 16)));
                if (c) { buf += c; i += m[0].length; continue; }
            } else if ((ch === 'h' || ch === 'H') && !/[\p{L}\p{N}]$/u.test(buf.slice(-2))) {
                const m = at(/https?:\/\/[^\s<>"`[\]，。、！？：；）】」』]{1,4096}/iy, i);
                if (m) {
                    const url = withoutEnd(m[0]);
                    push({ type: 'link', href: url, children: [url] });
                    i += url.length;
                    continue;
                }
            } else if ((ch === '[' || (ch === '!' && text[i + 1] === '[')) && marks < MAX_MARKS) {
                marks += 1;
                const image = ch === '!';
                push({ type: 'open', text: image ? '![' : '[' });
                brackets.push({ at: parts.length - 1, image });
                i += image ? 2 : 1;
                continue;
            } else if (ch === ']' && brackets.length) {
                const open = brackets.pop();
                const to = text[i + 1] === '(' ? address(text, i + 2) : null;
                if (to) {
                    flush();
                    const children = withoutLinks(emphasis(parts.splice(open.at).slice(1)));
                    parts.push(open.image ? { type: 'image', href: to.href, alt: plain(children) } : { type: 'link', href: to.href, children });
                    if (!open.image) brackets.length = 0; // no link inside a link
                    i = to.end;
                    continue;
                }
            } else if ((ch === '*' || ch === '_' || ch === '~') && marks < MAX_MARKS) {
                const run = at(ch === '*' ? /\*+/y : ch === '_' ? /_+/y : /~+/y, i)[0];
                const mark = ch === '~' && run.length !== 2 ? null : markAt(text, i, run);
                if (mark) { marks += 1; push(mark); } else buf += run;
                i += run.length;
                continue;
            }
            buf += ch;
            i += 1;
        }
        flush();
        return emphasis(parts);
    }

    /** Where the run of n ` that ends a piece of code begins, or -1. */
    function codeEnd(text, from, n, noEnd) {
        if (noEnd.has(n)) return -1;
        for (let i = text.indexOf('`', from); i >= 0; i = text.indexOf('`', i)) {
            let end = i;
            while (text[end] === '`') end += 1;
            if (end - i === n) return i;
            i = end;
        }
        noEnd.add(n);
        return -1;
    }

    const character = (code) => (code > 0 && code <= 0x10ffff && !(code >= 0xd800 && code <= 0xdfff) ? String.fromCodePoint(code) : null);

    /** A web address in running text, without the . or ) of the sentence around it. */
    function withoutEnd(url) {
        let end = url.length;
        let open = 0;
        for (const ch of url) { if (ch === '(') open += 1; else if (ch === ')') open -= 1; }
        for (; end > 0; end--) {
            const ch = url[end - 1];
            if (ch === ')' && open < 0) open += 1;
            else if (!/[.,:;!?'*_~|}]/.test(ch)) break;
        }
        return url.slice(0, end);
    }

    /** The address in [words](address "title"), from just after the ( : { href, end } or null. */
    function address(text, i) {
        const limit = Math.min(text.length, i + MAX_ADDRESS * 2);
        while (i < limit && text[i] === ' ') i += 1;
        let href = '';
        if (text[i] === '<') {
            const end = text.indexOf('>', i);
            if (end < 0 || end > limit || text.slice(i, end).includes('\n')) return null;
            href = text.slice(i + 1, end);
            i = end + 1;
        } else {
            let depth = 0;
            for (; i < limit && !/\s/.test(text[i]); i++) {
                if (text[i] === '(') depth += 1;
                if (text[i] === ')') { if (depth === 0) break; depth -= 1; }
                href += text[i];
            }
        }
        while (i < limit && /\s/.test(text[i])) i += 1;
        const quote = text[i] === '"' || text[i] === "'" ? text[i] : null;
        if (quote) {
            const end = text.indexOf(quote, i + 1);
            if (end < 0 || end > limit) return null;
            i = end + 1;
            while (i < limit && /\s/.test(text[i])) i += 1;
        }
        return text[i] === ')' && href ? { href, end: i + 1 } : null;
    }

    /** A run of * _ or ~~, with whether it can begin and end emphasis (CommonMark's rules). */
    function markAt(text, i, run) {
        const before = i > 0 ? [...text.slice(Math.max(0, i - 2), i)].pop() : ' ';
        const after = i + run.length < text.length ? String.fromCodePoint(text.codePointAt(i + run.length)) : ' ';
        const space = (c) => /\s/.test(c);
        const punct = (c) => PUNCTUATION.test(c);
        const edge = (c) => space(c) || punct(c) || NO_SPACES.test(c);
        const left = !space(after) && (!punct(after) || edge(before));
        const right = !space(before) && (!punct(before) || edge(after));
        const word = run[0] === '_';
        return { type: 'mark', ch: run[0], n: run.length, size: run.length,
            opens: left && (!word || !right || punct(before)), closes: right && (!word || !left || punct(after)) };
    }

    /** Pairs the marks: what lies between two of them becomes bold, italic or struck through. */
    function emphasis(parts) {
        const out = [];
        const openers = []; // indexes in out
        for (const part of parts) {
            if (part.type !== 'mark') { out.push(part); continue; }
            const mark = { ...part };
            while (mark.closes && mark.n > 0) {
                let k = openers.length - 1;
                while (k >= 0 && !pairs(out[openers[k]], mark)) k -= 1;
                if (k < 0) break;
                const from = openers[k];
                const opener = out[from];
                const n = opener.n >= 2 && mark.n >= 2 ? 2 : 1;
                const node = { type: mark.ch === '~' ? 'del' : n === 2 ? 'strong' : 'em', children: out.splice(from + 1).map(asText) };
                openers.length = k;
                opener.n -= n;
                mark.n -= n;
                if (opener.n > 0) openers.push(from); else out.pop();
                out.push(node);
            }
            if (mark.n > 0) {
                out.push(mark);
                if (mark.opens) openers.push(out.length - 1);
            }
        }
        return out.map(asText);
    }

    /** An address in the words of a link is only words: the link goes elsewhere. */
    const withoutLinks = (nodes) => nodes.flatMap((n) => (n.type === 'link' ? n.children
        : n.children ? [{ ...n, children: withoutLinks(n.children) }] : [n]));
    const pairs = (opener, closer) => opener.ch === closer.ch
        && !((opener.closes || closer.opens) && (opener.size + closer.size) % 3 === 0 && (opener.size % 3 || closer.size % 3));
    const asText = (n) => (n.type === 'mark' ? n.ch.repeat(n.n) : n.type === 'open' ? n.text : n);
    const plain = (nodes) => nodes.map((n) => (typeof n === 'string' ? n : n.type === 'br' ? ' ' : n.text || n.alt || plain(n.children || []))).join('');

    // ─── The page's elements ─────────────────────────────────────────────────

    /** The address, when it is one a link may open; otherwise null. */
    function webAddress(href) {
        if (href.length > MAX_ADDRESS || !/^https?:\/\//i.test(href)) return null;
        let u;
        try { u = new URL(href); } catch (_) { return null; }
        return u.hostname && !u.username && !u.password ? u : null;
    }

    function make(doc, tag, props = {}) {
        const el = doc.createElement(tag);
        for (const [k, v] of Object.entries(props)) el.setAttribute(k, v);
        return el;
    }

    /** Whether the words of a link already are the site it goes to. */
    function namesSite(words, url) {
        const w = words.trim();
        const u = /\s/.test(w) ? null : webAddress(/^https?:\/\//i.test(w) ? w : `https://${w}`);
        return !!u && u.hostname === url.hostname && w.toLowerCase().includes(url.hostname);
    }

    function addLink(doc, el, href, children, words, opts) {
        const url = webAddress(href);
        if (!url) {
            addText(doc, el, children, opts);
            el.append(` (${href})`);
            return;
        }
        const a = make(doc, 'a', { href: url.href, title: url.href, target: '_blank', rel: 'noopener noreferrer' });
        addText(doc, a, children, opts);
        el.append(a);
        if (!namesSite(words, url)) {
            const site = make(doc, 'span', { class: 'md-site' });
            site.textContent = ` (${url.hostname})`;
            el.append(site);
        }
    }

    function addText(doc, el, nodes, opts = {}) {
        for (const n of nodes) {
            if (typeof n === 'string') el.append(doc.createTextNode(n));
            else if (n.type === 'br') el.append(make(doc, 'br'));
            else if (n.type === 'code') {
                const code = make(doc, 'code', { dir: 'ltr' });
                code.textContent = n.text;
                el.append(code);
            } else if (n.type === 'math') el.append(formula(doc, 'code', n.text, false, opts));
            else if (n.type === 'link') addLink(doc, el, n.href, n.children, plain(n.children), opts);
            else if (n.type === 'image') addLink(doc, el, n.href, [`🖼 ${n.alt || 'picture'}`], '', opts);
            else {
                const inner = make(doc, n.type);
                addText(doc, inner, n.children, opts);
                el.append(inner);
            }
        }
        return el;
    }

    function formula(doc, tag, tex, alone, opts) {
        const el = make(doc, tag, { class: 'md-math', dir: 'ltr' });
        const draw = opts.math || (root.Formulas && root.Formulas.draw);
        if (draw) draw(el, tex, alone); else el.textContent = tex;
        return el;
    }

    function codeBlock(doc, block, opts) {
        const el = make(doc, 'div', { class: 'md-code' });
        const head = make(doc, 'div', { class: 'md-code-head' });
        const lang = make(doc, 'span');
        lang.textContent = block.lang || 'text';
        head.append(lang);
        if (opts.onCopy) {
            const copy = make(doc, 'button', { type: 'button', class: 'md-copy' });
            copy.textContent = 'Copy';
            copy.addEventListener('click', () => opts.onCopy(block.text, copy));
            head.append(copy);
        }
        const pre = make(doc, 'pre', { dir: 'ltr' });
        const code = make(doc, 'code');
        code.textContent = block.text;
        pre.append(code);
        el.append(head, pre);
        return el;
    }

    /**
     * Sets the direction of a list, a quote or a table from the first letter
     * in it. dir="auto" can't: the browser leaves out text that is in an
     * element with a dir of its own, and here all of it is.
     */
    const RIGHT_TO_LEFT = /^[\p{Script=Arabic}\p{Script=Hebrew}\p{Script=Syriac}\p{Script=Thaana}\p{Script=Nko}]/u;
    function directed(el) {
        const letter = /\p{L}/u.exec(el.textContent);
        el.setAttribute('dir', letter && RIGHT_TO_LEFT.test(letter[0]) ? 'rtl' : 'ltr');
        return el;
    }

    function element(doc, block, opts) {
        const text = (tag, t, props) => addText(doc, make(doc, tag, { ...props, dir: 'auto' }), readText(t), opts);
        const inside = (el, blocks) => { for (const b of blocks) el.append(element(doc, b, opts)); return el; };
        switch (block.type) {
        case 'heading': return text(`h${block.level}`, block.text);
        case 'rule': return make(doc, 'hr');
        case 'code': return codeBlock(doc, block, opts);
        case 'math': return formula(doc, 'div', block.text, true, opts);
        case 'quote': return directed(inside(make(doc, 'blockquote'), block.blocks));
        case 'list': {
            const list = make(doc, block.ordered ? 'ol' : 'ul', block.ordered && block.start !== 1 ? { start: block.start } : {});
            for (const item of block.items) list.append(inside(make(doc, 'li'), item));
            return directed(list);
        }
        case 'table': {
            const row = (cells, tag) => {
                const tr = make(doc, 'tr');
                cells.forEach((c, k) => tr.append(text(tag, c, block.align[k] ? { class: `md-${block.align[k]}` } : {})));
                return tr;
            };
            const head = make(doc, 'thead');
            head.append(row(block.head, 'th'));
            const table = make(doc, 'table');
            table.append(head);
            if (block.rows.length) {
                const body = make(doc, 'tbody');
                for (const r of block.rows) body.append(row(r, 'td'));
                table.append(body);
            }
            const wide = make(doc, 'div', { class: 'md-table' });
            wide.append(directed(table));
            return wide;
        }
        default: return text('p', block.text);
        }
    }

    const parse = (text) => readBlocks(String(text).split(/\r\n|\n|\r/), 0);

    const drawn = new WeakMap(); // element -> the src of each block in it

    function show(el, text, opts = {}) {
        const blocks = parse(text);
        const before = drawn.get(el) || [];
        let same = 0;
        while (same < before.length && same < blocks.length && before[same] === blocks[same].src) same += 1;
        while (el.childNodes.length > same) el.removeChild(el.lastChild);
        for (const b of blocks.slice(same)) el.append(element(el.ownerDocument, b, opts));
        drawn.set(el, blocks.map((b) => b.src));
    }

    const api = { parse, show };
    root.Markdown = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
