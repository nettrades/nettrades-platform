// =============================================================================
// FILE: launcher/test-e2e/formulas.js
// PURPOSE:
//   Formulas in an answer (#296), in the real Launcher page with its rules for
//   scripts and styles, and a stand-in for the main process
//   (chat-stream-stub-preload.js). It checks:
//     - the font that comes with the page is used, so every sign is there;
//     - a formula is drawn, in a line and on a line of its own, with parts
//       above and below each other, and one being written waits for its end;
//     - one with a mistake, or that wants a link or a picture, stays as written;
//     - a wide one scrolls in its own place and doesn't widen the chat.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:formulas   (needs a display). SHOTS=/a/folder keeps
//   pictures.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

const WIDE = Array.from({ length: 60 }, (_, i) => `a_{${i}}`).join(' + ');
const PIECES = [
    'The equation \\(ax^2 + bx + c = 0\\) has two solutions:\n\n\\[\nx = \\frac{-b \\pm \\sq',
    'rt{b^2 - 4ac}}{2a}\n\\]\n\n$$\\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix} \\cdot \\vec{v} = \\int_0^\\infty e^{-x^2}\\,dx = \\frac{\\sqrt{\\pi}}{2}$$\n\n',
    `A mistake: \\(\\frac{a\\). A link: \\(\\href{https://example.org}{x}\\).\n\n$$${WIDE}$$\n\nIt costs $5 or $6.`,
];
const AS_WRITTEN = ['\\frac{a', '\\href{https://example.org}{x}'];

app.whenReady().then(async () => {
    const checks = {};
    process.env.NT_TEST_STREAMS = JSON.stringify([PIECES]);
    const p = await open('chat-stream-stub-preload.js');
    const { js, until } = p;
    await until('the chat', "document.getElementById('chat-input')");
    await js("(() => { const box = document.getElementById('chat-input'); box.value = 'Solve it'; box.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()");
    await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
    await js('window.__chatSend(1); 0;');
    await until('the first formula', "document.querySelector('.md-math.drawn math')");
    checks.oneBeingWrittenIsNoError = await js("!document.querySelector('.md merror, .md .temml-error')");
    await js('window.__chatSend(9); window.__chatEnd(); 0;');
    await until('the whole answer', "document.querySelector('.md').textContent.includes('It costs $5 or $6.')");
    checks.inALineAndAlone = await js("document.querySelectorAll('p .md-math.drawn math').length === 1 && document.querySelectorAll('div.md-math.drawn math').length === 3");
    checks.aFractionIsHigh = await js("(() => { const [top, under] = document.querySelector('div.md-math mfrac').children; return top.getBoundingClientRect().bottom <= under.getBoundingClientRect().top + 3; })()");
    checks.itsFontIsThere = await js("document.fonts.ready.then(() => [...document.fonts].filter((f) => f.family.includes('Formulas')).map((f) => f.status).join() === 'loaded' && document.fonts.check('16px Formulas', '\\u{1d70b}'))");
    checks.aMatrixHasRows = await js("(() => { const [one, , three] = document.querySelectorAll('.md mtable mn'); const size = parseFloat(getComputedStyle(one).fontSize); return three.getBoundingClientRect().top - one.getBoundingClientRect().top >= 1.1 * size; })()");
    checks.bracketsGrow = await js("(() => { const table = document.querySelector('.md mtable'); return table.previousElementSibling.getBoundingClientRect().height >= 0.8 * table.getBoundingClientRect().height; })()");
    checks.othersAsWritten = JSON.stringify(await js("[...document.querySelectorAll('.md-math:not(.drawn)')].map((e) => e.textContent)")) === JSON.stringify(AS_WRITTEN) && await js("!document.querySelector('.md a')");
    checks.aWideOneScrolls = await js("(() => { const wide = [...document.querySelectorAll('div.md-math')].pop(); const list = document.getElementById('chat-messages'); return wide.scrollWidth > wide.clientWidth + 50 && list.scrollWidth <= list.clientWidth + 1; })()");
    if (process.env.SHOTS) {
        await js('new Promise((r) => setTimeout(r, 400))');
        await p.win.webContents.capturePage();
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/formulas.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    checks.noCspViolation = p.violations.length === 0;
    finish(checks, { violations: p.violations });
});
