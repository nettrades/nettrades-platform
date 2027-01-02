// =============================================================================
// FILE: launcher/explain.js
// PURPOSE:
//   An explanation beside an option, for the panels that the Launcher and the
//   Coordinator's web pages share:
//
//     explained('Batch', 'How many examples it reads at once.', input)
//
//   gives the name of the option with a small "?" after it, and the option below.
//   The explanation opens when the mouse is over the name, when the "?" is reached
//   with the keyboard, and when it is tapped. It stays while the mouse is over it,
//   and Escape closes it (WCAG 2.2, 1.4.13). A screen reader says it with the option.
//   How it looks: connections-admin.css.
//
//   Use it for what helps a person to decide. What somebody must know before they
//   go on stands on the page itself, where nobody can miss it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */
/* exported explained */

let explainedSoFar = 0; // each pair of option and explanation has ids of its own

/** An option with its name and an explanation. control: an input, a select, ... */
function explained(name, text, control) {
    explainedSoFar += 1;
    const id = `explained-${explainedSoFar}`;
    control.id = control.id || id;
    control.setAttribute('aria-describedby', `${id}-text`);
    const mark = h('button', { type: 'button', class: 'explained-mark', 'aria-label': `What is “${name}”?`, 'aria-describedby': `${id}-text` }, '?');
    const line = h('span', {
        class: 'explained',
        // Closed with Escape, it stays closed until somebody comes back to it.
        keydown: (e) => { if (e.key === 'Escape') { line.classList.add('explained-closed'); e.stopPropagation(); } },
        mouseenter: () => line.classList.remove('explained-closed'),
        focusin: () => line.classList.remove('explained-closed'),
        // Safari doesn't focus a button that is clicked, and so wouldn't open it.
        click: (e) => { if (e.target === mark) mark.focus(); },
    }, h('label', { for: control.id }, name), mark, h('span', { class: 'explained-text', id: `${id}-text`, role: 'tooltip' }, text));
    return h('div', { class: 'connections-field' }, line, control);
}
