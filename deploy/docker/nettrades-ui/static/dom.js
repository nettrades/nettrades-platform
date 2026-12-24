// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/dom.js
// PURPOSE:
//   Builds the parts of a page, for chat.js and admin.js:
//
//     h('div', { class: 'card' },
//         h('h3', {}, node.hostname),
//         h('button', { class: 'btn', click: () => stop(node) }, 'Stop'))
//
//   A string is always set as text, never read as HTML, so a name or a
//   message can contain anything. The browser enforces it as well: the
//   policy in app/headers.py refuses to turn a string into HTML.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* exported h */

/**
 * An element. A property whose value is a function handles the event of that
 * name; any other is an attribute, left out when it is null or false. What
 * follows is what is in it: elements, texts, or lists of them. Null, false
 * and empty texts are left out.
 */
function h(tag, props, ...inside) {
    const el = document.createElement(tag);
    for (const [name, value] of Object.entries(props)) {
        if (typeof value === 'function') el.addEventListener(name, value);
        else if (value !== null && value !== undefined && value !== false) el.setAttribute(name, value);
    }
    el.append(...inside.flat(Infinity).filter((x) => ![null, undefined, false, ''].includes(x)));
    return el;
}
