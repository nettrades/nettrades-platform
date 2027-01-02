// =============================================================================
// FILE: launcher/formulas.js
// PURPOSE:
//   Draws the formulas in an answer (#296). Models write them as LaTeX, such as
//   \frac{a}{b}; markdown.js finds them, and this turns them into MathML,
//   which the browser draws itself, and a screen reader reads aloud. The web
//   chat uses the same file.
//
//   The work is done by Temml (temml.js, MIT, licences/temml.txt), which is
//   used as its makers publish it. test/formulas.test.js compares it with the
//   package that package.json names, so a new version can't be forgotten here.
//
//   Safety. An answer may repeat what somebody else wrote, so a formula is not
//   trusted either:
//     - Temml builds elements and sets text. It never reads text as HTML;
//     - trust is off: a formula has no links, pictures, classes or styles of
//       its own. One that asks for them is shown as written;
//     - its length, the size of what it draws and the number of its
//       abbreviations have a limit, so none can hold up the page.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    const { temml } = root; // temml.js, loaded before this file

    const MOST = 5000; // characters. A whole page of equations has fewer
    const options = (alone) => ({
        displayMode: !!alone, throwOnError: true, strict: false, trust: false,
        maxSize: [20, 200], maxExpand: 500,
        macros: {}, // new each time: a formula leaves nothing behind for the next one
    });

    /** Draws tex in el. alone: on a line of its own. What can't be drawn is shown as written. */
    function draw(el, tex, alone) {
        try {
            if (tex.length > MOST) throw new RangeError('too long');
            temml.render(tex, el, options(alone));
            el.classList.add('drawn');
        } catch {
            // Models make mistakes, and not everything in LaTeX is a formula.
            el.textContent = tex;
        }
    }

    const api = Object.freeze({ draw, options, MOST });
    root.Formulas = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
