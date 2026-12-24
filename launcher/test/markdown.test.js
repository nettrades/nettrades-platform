// =============================================================================
// FILE: launcher/test/markdown.test.js
// PURPOSE:
//   How an answer is shown (launcher/markdown.js): what each kind of
//   Markdown becomes, and the safety rules. Nothing in an answer becomes
//   HTML, a picture is never fetched, and a link shows where it goes.
//   A small stand-in for the page's document (FakeDocument) builds the
//   elements; setting innerHTML on it fails the test.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const { parse, show } = require('../markdown');

// ---- a stand-in for the document ----
class FakeNode {
    constructor(doc, tag, text) {
        this.ownerDocument = doc; this.tag = tag; this.childNodes = []; this.attrs = {}; this.on = {}; this.data = text;
    }
    get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
    appendChild(n) { this.childNodes.push(n); return n; }
    append(...ns) { for (const n of ns) this.appendChild(typeof n === 'string' ? this.ownerDocument.createTextNode(n) : n); }
    removeChild(n) { this.childNodes.splice(this.childNodes.indexOf(n), 1); return n; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return this.attrs[k]; }
    addEventListener(k, f) { this.on[k] = f; }
    set className(v) { this.attrs.class = v; }
    get className() { return this.attrs.class || ''; }
    get textContent() { return this.data !== undefined ? this.data : this.childNodes.map((c) => c.textContent).join(''); }
    set textContent(v) { this.childNodes = [new FakeNode(this.ownerDocument, null, String(v))]; }
    set innerHTML(_) { throw new Error('innerHTML must never be set'); }
    set outerHTML(_) { throw new Error('outerHTML must never be set'); }
    insertAdjacentHTML() { throw new Error('insertAdjacentHTML must never be called'); }
}
const doc = {
    createElement: (t) => new FakeNode(doc, t),
    createTextNode: (s) => new FakeNode(doc, null, s),
};
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
// The elements as text, without the attributes that every block has.
function markup(n) {
    if (n.data !== undefined) return esc(n.data);
    const attrs = Object.entries(n.attrs).filter(([k, v]) => !(k === 'dir' && (v === 'auto' || /^(ul|ol|blockquote|table)$/.test(n.tag))))
        .map(([k, v]) => ` ${k}="${esc(v)}"`).join('');
    const inner = n.childNodes.map(markup).join('');
    return `<${n.tag}${attrs}>${inner}${n.tag === 'br' || n.tag === 'hr' ? '' : `</${n.tag}>`}`;
}
const box = () => new FakeNode(doc, 'div');
function shown(text, opts) { const el = box(); show(el, text, opts); return el.childNodes.map(markup).join('\n'); }
const find = (n, tag) => [...(n.tag === tag ? [n] : []), ...n.childNodes.flatMap((c) => find(c, tag))];

// ---- paragraphs and text ----
test('paragraphs, and a new line stays a new line', () => {
    assert.strictEqual(shown('One\ntwo\n\nThree'), '<p>One<br>two</p>\n<p>Three</p>');
    assert.strictEqual(shown(''), '');
    assert.strictEqual(shown('  \n\n '), '');
    assert.strictEqual(shown('Windows\r\nline\r\n\r\nends'), '<p>Windows<br>line</p>\n<p>ends</p>');
});

test('bold, italic, struck through and code', () => {
    assert.strictEqual(shown('**bold** and *italic* and ***both***'),
        '<p><strong>bold</strong> and <em>italic</em> and <em><strong>both</strong></em></p>');
    assert.strictEqual(shown('__bold__ _italic_ ~~gone~~ `a*b*c`'),
        '<p><strong>bold</strong> <em>italic</em> <del>gone</del> <code dir="ltr">a*b*c</code></p>');
    assert.strictEqual(shown('**bold with *italic* inside**'), '<p><strong>bold with <em>italic</em> inside</strong></p>');
    assert.strictEqual(shown('``a ` b``'), '<p><code dir="ltr">a ` b</code></p>');
});

test('signs that are not formatting stay as they are', () => {
    for (const t of ['2 * 3 * 4 = 24', 'snake_case_name and other_name', 'about ~5 to ~10 minutes', 'a * b', '5 < 6 > 4', 'x[1] and y[2]',
        'half **open', 'half `open', '* ', 'C:\\Users\\me', '$5 and $10', '#hashtag', '1986. was a year?'.slice(0, 4), 'R&D and AT&T', '~single~']) {
        assert.strictEqual(shown(`x ${t}`), `<p>x ${esc(t.trimEnd())}</p>`, t);
    }
    assert.strictEqual(shown('\\*not italic\\* and \\# no heading'), '<p>*not italic* and # no heading</p>');
    assert.strictEqual(shown('&lt;b&gt; &amp; &nbsp;| &copy; &#8364; &#x20AC; &unknown;'), '<p>&lt;b&gt; &amp; \u00a0| © € € &amp;unknown;</p>');
});

test('bold works next to Chinese and Japanese text, which has no spaces', () => {
    assert.strictEqual(shown('**注意：**请先保存。'), '<p><strong>注意：</strong>请先保存。</p>');
    assert.strictEqual(shown('これは**「重要」**です'), '<p>これは<strong>「重要」</strong>です</p>');
});

// ---- blocks ----
test('headings', () => {
    assert.strictEqual(shown('# One\n### Three ###\ntext'), '<h1>One</h1>\n<h3>Three</h3>\n<p>text</p>');
    assert.strictEqual(shown('Title\n====='), '<h1>Title</h1>');
    // A line under a sentence is a line, not a very large sentence.
    assert.strictEqual(shown('A sentence.\n---\nNext'), '<p>A sentence.</p>\n<hr>\n<p>Next</p>');
    assert.strictEqual(shown('####### seven'), '<p>####### seven</p>');
});

test('code blocks keep every character', () => {
    const el = box();
    show(el, 'Run:\n```python\nif a < b:\n\tprint("**x**")\n\n# done\n```\nafter');
    assert.strictEqual(el.childNodes.length, 3);
    const [code] = find(el, 'pre');
    assert.strictEqual(code.textContent, 'if a < b:\n\tprint("**x**")\n\n# done');
    assert.match(markup(el.childNodes[1]), /<span[^>]*>python<\/span>/);
    // ~~~ too, longer fences around shorter ones, and a fence with no end yet.
    assert.strictEqual(find((show(el, '~~~\n```\n~~~'), el), 'pre')[0].textContent, '```');
    assert.strictEqual(find((show(el, '````\n```\ninner\n```\n````'), el), 'pre')[0].textContent, '```\ninner\n```');
    assert.strictEqual(find((show(el, '```js\nlet a'), el), 'pre')[0].textContent, 'let a');
    assert.strictEqual(find((show(el, 'text\n\n    indented\n      more\n\ntext'), el), 'pre')[0].textContent, 'indented\n  more');
});

test('lists, nested lists and numbers', () => {
    assert.strictEqual(shown('- a\n- b'), '<ul><li><p>a</p></li><li><p>b</p></li></ul>');
    assert.strictEqual(shown('3. c\n4. d'), '<ol start="3"><li><p>c</p></li><li><p>d</p></li></ol>');
    const nested = '<ul><li><p>a</p><ul><li><p>a1</p></li><li><p>a2</p></li></ul></li><li><p>b</p></li></ul>';
    for (const pad of ['  ', '   ', '    ', '\t']) assert.strictEqual(shown(`* a\n${pad}* a1\n${pad}* a2\n* b`), nested, JSON.stringify(pad));
    // Models often indent by two under a number, where three are needed.
    assert.strictEqual(shown('1. a\n  - a1\n2. b'), '<ol><li><p>a</p><ul><li><p>a1</p></li></ul></li><li><p>b</p></li></ol>');
    assert.strictEqual(shown('Steps:\n1. a\n\n   more\n\n2. b\nand on'),
        '<p>Steps:</p>\n<ol><li><p>a</p><p>more</p></li><li><p>b<br>and on</p></li></ol>');
    // A year at the start of a line is not a list.
    assert.strictEqual(shown('It was\n1986. A good year'), '<p>It was<br>1986. A good year</p>');
    assert.strictEqual(shown('- [ ] open\n- [x] done'), '<ul><li><p>☐ open</p></li><li><p>☑ done</p></li></ul>');
});

test('code inside a list item', () => {
    const el = box();
    show(el, '1. Install:\n   ```bash\n   npm ci\n     --quiet\n   ```\n2. Run');
    assert.strictEqual(find(el, 'li').length, 2);
    assert.strictEqual(find(find(el, 'li')[0], 'pre')[0].textContent, 'npm ci\n  --quiet');
    // In a nested list, the end of the code is its end for the outer list too.
    show(el, '- a\n  - ```\n    x\n    ```\n- b');
    assert.strictEqual(el.childNodes.map(markup).join('').replace(/<div class="md-code-head">.*?<\/div>/, ''),
        '<ul><li><p>a</p><ul><li><div class="md-code"><pre dir="ltr"><code>x</code></pre></div></li></ul></li><li><p>b</p></li></ul>');
    // Code that is not indented like its item still belongs to it.
    show(el, '1. Save this:\n   ```\nx = 1\n   ```\n2. Run');
    assert.strictEqual(find(el, 'li').length, 2);
    assert.strictEqual(find(el, 'pre')[0].textContent, 'x = 1');
});

test('text right after a list or a quote goes on only in an open paragraph', () => {
    const plain = (t) => shown(t).replace(/<div class="md-code-head">.*?<\/div>/g, '');
    const code = '<div class="md-code"><pre dir="ltr"><code>x</code></pre></div>';
    assert.strictEqual(plain('- a\nb'), '<ul><li><p>a<br>b</p></li></ul>');
    assert.strictEqual(plain('- ```\n  x\n  ```\nafter'), `<ul><li>${code}</li></ul>\n<p>after</p>`);
    assert.strictEqual(plain('- # T\nafter'), '<ul><li><h1>T</h1></li></ul>\n<p>after</p>');
    assert.strictEqual(plain('1.\nafter'), '<ol><li></li></ol>\n<p>after</p>');
    assert.strictEqual(plain('> a\nb'), '<blockquote><p>a<br>b</p></blockquote>');
    assert.strictEqual(plain('> ```\n> x\n> ```\nafter'), `<blockquote>${code}</blockquote>\n<p>after</p>`);
    assert.strictEqual(plain('> ```\n> x\nafter'), `<blockquote>${code}</blockquote>\n<p>after</p>`);
});

test('quotes', () => {
    assert.strictEqual(shown('> one\n> two\n>\n> - item\n\nafter'),
        '<blockquote><p>one<br>two</p><ul><li><p>item</p></li></ul></blockquote>\n<p>after</p>');
});

test('tables, with alignment, formatting and a | inside a cell', () => {
    assert.strictEqual(shown('Prices:\n| Item | Price |\n|:--|--:|\n| **Tea** | 2 |\n| a \\| b | |\n\nafter'),
        '<p>Prices:</p>\n<div class="md-table"><table><thead><tr><th class="md-left">Item</th><th class="md-right">Price</th></tr></thead>'
        + '<tbody><tr><td class="md-left"><strong>Tea</strong></td><td class="md-right">2</td></tr>'
        + '<tr><td class="md-left">a | b</td><td class="md-right"></td></tr></tbody></table></div>\n<p>after</p>');
    // Without the outer lines, and rows that are too short or too long.
    assert.strictEqual(find((() => { const el = box(); show(el, 'a | b\n--- | ---\n1\n1 | 2 | 3'); return el; })(), 'td').map((c) => c.textContent).join(), '1,,1,2');
    assert.strictEqual(shown('a | b\nc | d'), '<p>a | b<br>c | d</p>');
    assert.strictEqual(shown('| a |\n|---|\n| one<br>two |').includes('one<br>two'), true);
    assert.doesNotMatch(shown('| only |\n|---|'), /tbody/);
});

test('formulas are shown as written, without their marks being read as formatting', () => {
    assert.strictEqual(shown('So \\(a_1 * b_1 * c\\) holds'), '<p>So <code class="md-math" dir="ltr">a_1 * b_1 * c</code> holds</p>');
    assert.strictEqual(shown('\\[\nx = \\frac{a}{b}\n- 1\n\\]'), '<div class="md-math" dir="ltr">x = \\frac{a}{b}\n- 1</div>');
    assert.strictEqual(shown('$$E = mc^2$$'), '<div class="md-math" dir="ltr">E = mc^2</div>');
    // A page that can draw formulas gets the element, the formula and whether it stands alone.
    const drawn = [];
    show(box(), 'x \\(a\\)\n\n$$b$$', { math: (el, tex, alone) => drawn.push([el.tag, tex, alone]) });
    assert.deepStrictEqual(drawn, [['code', 'a', false], ['div', 'b', true]]);
});

test('each block finds its own reading direction, and code is always left to right', () => {
    const el = box();
    show(el, 'عاصمة قطر هي الدوحة.\n\n# one\n\n```\nx\n```\n\n| a |\n|---|\n| b |');
    for (const tag of ['p', 'h1', 'th', 'td']) for (const n of find(el, tag)) assert.strictEqual(n.getAttribute('dir'), 'auto', tag);
    assert.strictEqual(find(el, 'pre')[0].getAttribute('dir'), 'ltr');
    // What has text only inside other blocks takes the direction of its
    // first letter, so bullets, the line beside a quote and the order of a
    // table's columns are on the side the text begins.
    const dirs = (t, tag) => { show(el, t); return find(el, tag).map((n) => n.getAttribute('dir')); };
    assert.deepStrictEqual(dirs('- **الهواء:** نظيف\n- two', 'ul'), ['rtl']);
    assert.deepStrictEqual(dirs('1. שלום\n   - english', 'ol'), ['rtl']);
    assert.deepStrictEqual(dirs('1. שלום\n   - english', 'ul'), ['ltr']);
    assert.deepStrictEqual(dirs('> 1. نعم', 'blockquote'), ['rtl']);
    assert.deepStrictEqual(dirs('| السعر | b |\n|---|---|\n| 1 | 2 |', 'table'), ['rtl']);
    assert.deepStrictEqual(dirs('- 100 %\n- 5', 'ul'), ['ltr']);
    assert.deepStrictEqual(dirs('- one: عربي', 'ul'), ['ltr']);
});

// ---- safety ----
test('HTML in an answer is text', () => {
    const bad = '<img src=x onerror=alert(1)><script>alert(1)</script><b>no</b> <a href="javascript:alert(1)">x</a><!-- c -->';
    assert.strictEqual(shown(bad), `<p>${esc(bad)}</p>`);
    const el = box();
    show(el, `| ${bad.replace(/\|/g, '')} |\n|---|\n| <iframe src=//x> |\n\n- <svg onload=x>\n\n# <h1>\n\n> <style>`);
    const allowed = new Set(['div', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'ul', 'li', 'p', 'h1', 'blockquote']);
    const tags = (n) => [n.tag, ...n.childNodes.filter((c) => c.tag).flatMap(tags)];
    for (const t of tags(el)) assert.ok(allowed.has(t), `unexpected <${t}>`);
});

test('a link opens outside the Launcher and shows the site it goes to', () => {
    const a = (t) => shown(t);
    assert.strictEqual(a('[the guide](https://docs.example.com/a?b=1&c=2 "x")'),
        '<p><a href="https://docs.example.com/a?b=1&amp;c=2" title="https://docs.example.com/a?b=1&amp;c=2" target="_blank" rel="noopener noreferrer">the guide</a>'
        + '<span class="md-site"> (docs.example.com)</span></p>');
    // The words are the address: nothing to add.
    assert.doesNotMatch(a('See https://example.com/a.'), /md-site/);
    assert.match(a('See https://example.com/a.'), />https:\/\/example\.com\/a<\/a>\.<\/p>$/);
    assert.doesNotMatch(a('[example.com](https://example.com/)'), /md-site/);
    assert.match(a('<https://example.com/x>'), /<a href="https:\/\/example\.com\/x"/);
    // The words name another site than the one it goes to.
    assert.match(a('[https://shop.example](https://other.example/shop.example)'), /md-site"> \(other\.example\)/);
    assert.match(a('[shop.example/other.example](https://other.example/)'), /md-site"> \(other\.example\)/);
    // An address with letters that look like others is shown in its plain form.
    assert.match(a('[аpple.com](https://аpple.com/)'), /md-site"> \(xn--/);
    assert.match(a('(https://en.wikipedia.org/wiki/Tea_(meal))'), /href="https:\/\/en\.wikipedia\.org\/wiki\/Tea_\(meal\)"/);
});

test('only web addresses become links; any other address is shown as text', () => {
    for (const url of ['javascript:alert(1)', 'JaVaScRiPt:alert(1)', 'data:text/html,x', 'file:///etc/passwd', 'vbscript:x', 'ms-msdt:/id',
        'https://user:pass@example.com/', '//example.com', '/etc/passwd', 'mailto:a@b.c', `https://example.com/${'a'.repeat(3000)}`]) {
        const out = shown(`[click](${url})`);
        assert.doesNotMatch(out, /<a /, url);
        assert.ok(out.includes('click'), url);
        assert.ok(out.includes(esc(url)), `the address is hidden: ${url}`);
    }
});

test('a picture is never fetched: its description and address are shown', () => {
    const out = shown('![a chart](https://pics.example.com/c.png?d=secret)');
    assert.doesNotMatch(out, /<img/);
    assert.match(out, /<a href="https:\/\/pics\.example\.com\/c\.png\?d=secret"[^>]*>🖼 a chart<\/a><span class="md-site"> \(pics\.example\.com\)<\/span>/);
});

test('long and odd text is read quickly', () => {
    const n = 20000;
    const started = process.hrtime.bigint();
    for (const t of ['*', '**a', '_a ', '`', '[', '![', '[a](', '](', '> ', '- ', '|', '~~', '\\', '&', '<', ' ', '#', 'a*b_c', '`a``', '$$', '\\(', 'https://', '1. ', '\t', '*a **b ', '[a](https://a.example) '])
        for (const s of [t.repeat(n / t.length | 0), `${t}\n`.repeat(n / (t.length + 1) | 0)]) show(box(), s);
    const ms = Number(process.hrtime.bigint() - started) / 1e6;
    // Under a second on a desktop computer; more here, for a slow test computer.
    assert.ok(ms < 8000, `took ${Math.round(ms)} ms`);
    // Deep nesting ends in text, not in an error.
    assert.doesNotThrow(() => show(box(), `${'> '.repeat(5000)}x`));
    assert.doesNotThrow(() => show(box(), Array.from({ length: 200 }, (_, i) => `${'  '.repeat(i)}- x`).join('\n')));
    assert.doesNotThrow(() => show(box(), '['.repeat(5000) + 'x' + '](https://a.example)'.repeat(5000)));
});

// ---- an answer that is still being written ----
test('while an answer is written, finished blocks stay in place', () => {
    const el = box();
    const text = 'First paragraph.\n\n```js\nlet a = 1;\n```\n\n- one\n- two\n\nLast **words**.';
    let first = null;
    let code = null;
    for (let i = 1; i <= text.length; i++) {
        show(el, text.slice(0, i));
        if (i === text.indexOf('```js')) first = el.childNodes[0];
        if (i === text.indexOf('- one')) code = el.childNodes[1];
        if (first) assert.strictEqual(el.childNodes[0], first, `the first paragraph was redrawn at ${i}`);
        if (code) assert.strictEqual(el.childNodes[1], code, `the code was redrawn at ${i}`);
    }
    assert.strictEqual(el.childNodes.map(markup).join('\n'), shown(text), 'the end is the same as showing it at once');
});

test('every beginning of an answer can be shown, and nothing of it is lost', () => {
    const text = '# T\n\nA **b** [c](https://c.example/x) `d`\n\n1. e\n   - f\n\n| g | h |\n|---|---|\n| i | j |\n\n> k\n\n```\nl\n```\n\\(m\\)';
    for (let i = 0; i <= text.length; i++) assert.doesNotThrow(() => show(box(), text.slice(0, i)));
    const el = box();
    show(el, text);
    for (const letter of 'TAbcdefghijklm') assert.ok(el.textContent.includes(letter), letter);
});

test('Copy on a code block copies exactly the code', () => {
    const el = box();
    const copied = [];
    show(el, '```sh\necho "<hi>"\n```', { onCopy: (text, button) => copied.push([text, button.tag]) });
    const [button] = find(el, 'button');
    assert.strictEqual(button.textContent, 'Copy');
    button.on.click();
    assert.deepStrictEqual(copied, [['echo "<hi>"', 'button']]);
    show(el, '```\nx\n```\n');
    assert.strictEqual(find(el, 'button').length, 0, 'no button when nothing can copy');
});

test('parse gives plain data: the blocks and the text each came from', () => {
    const blocks = parse('# A\n\ntext\n- b');
    assert.deepStrictEqual(blocks.map((b) => [b.type, b.src]), [['heading', '# A'], ['paragraph', 'text'], ['list', '- b']]);
});
