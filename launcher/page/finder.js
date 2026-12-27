// =============================================================================
// FILE: launcher/page/finder.js
// PURPOSE:
//   Finding a screen or a setting by typing a word of it: Ctrl+K, or "Find"
//   in the menu. It knows every screen, also those that the Simple view leaves
//   out of the menu.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, icon, state, ViewLevel, PLACES, switchTab, openDialog, closeDialog */
/* exported openFinder, findPlaces */

/** The places for what was typed; the screens of this view first, then one whose name begins with it. */
function findPlaces(text) {
    const words = text.toLowerCase().split(/\s+/).filter(Boolean);
    const inView = (p) => ViewLevel.isVisible(state.viewLevel, p.screen.id);
    const rank = (p) => (inView(p) ? 0 : 3) + (p.name.toLowerCase().startsWith(words[0] || '') ? 0 : p.name.toLowerCase().includes(words[0] || '') ? 1 : 2);
    return PLACES.filter((p) => { const all = `${p.name} ${p.screen.name} ${p.about}`.toLowerCase(); return words.every((w) => all.includes(w)); })
        .sort((a, b) => rank(a) - rank(b));
}

function openFinder() {
    let found = [];
    let at = 0;
    const go = (place) => { closeDialog(); switchTab(place.id); };
    const list = h('ul', { role: 'listbox', id: 'finder-list', 'aria-label': 'Screens and settings' });
    const field = h('input', { type: 'text', autofocus: '', placeholder: 'Find a screen or a setting', role: 'combobox', 'aria-expanded': 'true', 'aria-controls': 'finder-list', 'aria-label': 'Find a screen or a setting',
        input: () => { at = 0; draw(); },
        keydown: (e) => {
            if (e.key === 'Enter' && found[at]) { e.preventDefault(); go(found[at]); }
            const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
            if (step && found.length) { e.preventDefault(); at = (at + step + found.length) % found.length; draw(); }
        } });
    function draw() {
        found = findPlaces(field.value);
        fill(list, ...(found.length ? found.map((p, i) => h('li', { role: 'option', id: `finder-${i}`, 'aria-selected': String(i === at), click: () => go(p) },
            icon(p.screen.icon), h('span', {}, p.name), p.screen.name !== p.name && h('small', {}, p.screen.name))) : [h('li', {}, 'Nothing has that name.')]));
        if (found.length) { field.setAttribute('aria-activedescendant', `finder-${at}`); list.children[at].scrollIntoView({ block: 'nearest' }); }
    }
    openDialog([field, list], { className: 'finder', top: true, label: 'Find' });
    draw();
}

document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'k') { e.preventDefault(); openFinder(); }
});
