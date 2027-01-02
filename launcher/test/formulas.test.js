// =============================================================================
// FILE: launcher/test/formulas.test.js
// PURPOSE:
//   Formulas in answers (#296): what Temml makes of them with our options
//   (formulas.js), and that the copies of Temml and of the font beside the page
//   are the packages that package.json names. test-e2e/formulas.js looks at the screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const temml = require('temml');

globalThis.temml = temml;
const { draw, options, MOST } = require('../formulas');
const ROOT = path.join(__dirname, '..');
const PACKAGE = path.join(ROOT, 'node_modules', 'temml');
const made = (tex, alone) => temml.renderToString(tex, options(alone));

test('the copy of Temml is the package that package.json names', () => {
    const read = (...name) => fs.readFileSync(path.join(...name), 'utf8');
    assert.strictEqual(JSON.parse(read(PACKAGE, 'package.json')).version, JSON.parse(read(ROOT, 'package.json')).devDependencies.temml, 'the version is exact, and installed');
    assert.ok(read(ROOT, 'temml.js') === read(PACKAGE, 'dist', 'temml.min.js'), 'copy node_modules/temml/dist/temml.min.js to launcher/temml.js, and compare formulas.css with Temml-Local.css');
    assert.ok(read(ROOT, 'licences', 'temml.txt').endsWith(read(PACKAGE, 'LICENSE')));
});

test('the font is the package that package.json names', () => {
    const bytes = (...name) => fs.readFileSync(path.join(ROOT, ...name));
    const font = ['node_modules', '@fontsource', 'stix-two-math'];
    assert.strictEqual(JSON.parse(bytes(...font, 'package.json')).version, JSON.parse(bytes('package.json')).devDependencies['@fontsource/stix-two-math']);
    assert.ok(bytes('stix-two-math.woff2').equals(bytes(...font, 'files', 'stix-two-math-latin-400-normal.woff2')), 'copy it from node_modules/@fontsource/stix-two-math/files');
    assert.ok(bytes('licences', 'stix-two-math.txt').equals(bytes(...font, 'LICENSE')));
});

test('what models write becomes MathML', () => {
    for (const tex of ['x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}', '\\int_0^\\infty e^{-x^2}\\,dx', '\\begin{pmatrix} 1 & 0 \\\\ 0 & 1 \\end{pmatrix}', '\\begin{aligned} a &= b \\\\ &= c \\end{aligned}',
        '\\text{speed} = 5\\,\\mathrm{km/h}', '\\sum_{n=1}^{N} \\hat{y}_n', '\\boxed{42}', '\\lim_{x \\to 0} \\ce{H2O}', '€5']) {
        assert.match(made(tex, true), /^<math/, tex);
    }
    assert.match(made('x', true), /display="block"/);
    assert.doesNotMatch(made('x', false), /display="block"/);
});

test('a formula has nothing of its own but signs', () => {
    for (const tex of ['\\href{https://example.org}{x}', '\\href{javascript:alert(1)}{x}', '\\url{https://example.org}', '\\includegraphics{https://example.org/a.png}', '\\class{btn}{x}', '\\id{chat-send}{x}', '\\style{color:red}{x}', '\\data{a=b}{x}']) {
        assert.throws(() => made(tex), { name: 'ParseError' }, tex);
    }
    assert.ok(!/<(img|script)/.test(made('\\text{<img src=x onerror="a">}')), 'text is text');
});

test('a formula can\'t hold up the page, and leaves nothing for the next one', () => {
    assert.throws(() => made('\\def\\a{\\a\\a}\\a'), /Too many expansions/);
    const begun = Date.now();
    for (const tex of ['{'.repeat(MOST), '\\frac{'.repeat(700), 'x^'.repeat(2500), `${'\\sqrt{'.repeat(700)}x${'}'.repeat(700)}`]) {
        try { made(tex); } catch { /* it may fail, and soon */ }
    }
    assert.ok(Date.now() - begun < 5000, `${Date.now() - begun} ms`);
    made('\\gdef\\mine{5}\\mine');
    assert.throws(() => made('\\mine'), { name: 'ParseError' });
});

test('what can\'t be drawn is shown as written', () => {
    for (const tex of ['\\frac{a', '\\nosuchthing{x}', 'x'.repeat(MOST + 1), '\\href{https://example.org}{x}']) {
        const el = { textContent: '', classList: { add: () => assert.fail('it was drawn') } };
        draw(el, tex, true);
        assert.strictEqual(el.textContent, tex);
    }
});
