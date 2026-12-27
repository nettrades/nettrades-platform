// =============================================================================
// FILE: launcher/spelling.js
// PURPOSE:
//   Checking spelling without the internet (#411): which languages there are,
//   which one this computer starts with, and the menu of the right mouse
//   button, where the corrections are. No Electron in here, so that
//   test/spelling.test.js can check every decision; main/spelling.js does it.
//
//   The dictionaries come with the Launcher (build-scripts/
//   fetch-dictionaries.js). Only languages whose licence lets us hand them on
//   beside the Launcher are in the list; licences/dictionaries has the texts.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

// id: Electron's name for the language. file: how its dictionary's name
// begins; Electron looks for exactly the name that its own release has.
const LANGUAGES = [
    { id: 'en-GB', name: 'English (UK)', file: 'en-GB' },
    { id: 'en-US', name: 'English (US)', file: 'en-US' },
    { id: 'en-AU', name: 'English (Australia)', file: 'en-AU' },
    { id: 'en-CA', name: 'English (Canada)', file: 'en-CA' },
    { id: 'fr', name: 'Français', file: 'fr-FR' },
    { id: 'nl', name: 'Nederlands', file: 'nl-NL' },
];

/** The dictionary of a language among the names of files, such as en-GB-10-2.bdic. */
function dictionaryOf(language, files) {
    const name = new RegExp(`^${language.file}-\\d+-\\d+\\.bdic$`);
    return files.find((file) => name.test(file));
}

/** The languages that can be checked with these files. */
const available = (files) => LANGUAGES.filter((language) => dictionaryOf(language, files));

/**
 * What is checked: what the person chose, also when that is nothing. Before
 * they chose, the first language of the computer. A second one doesn't count:
 * every word of the first would be marked as wrong.
 */
function chosen(saved, systemLanguages, files) {
    const there = available(files).map((language) => language.id);
    if (Array.isArray(saved)) return there.filter((id) => saved.includes(id));
    const first = String((systemLanguages || [])[0] || '').toLowerCase();
    const same = there.find((id) => id.toLowerCase() === first);
    const near = there.find((id) => id.toLowerCase().split('-')[0] === first.split('-')[0]);
    return [same || near].filter(Boolean);
}

/** Whether the page may ask for this: some of the languages that are there. */
const validChoice = (ids, files) => Array.isArray(ids) && new Set(ids).size === ids.length
    && ids.every((id) => available(files).some((language) => language.id === id));

/** One word, as the checker marks it. */
const validWord = (word) => typeof word === 'string' && /^\S{1,100}$/.test(word);

/**
 * The menu of the right mouse button, for Menu.buildFromTemplate; [] is no
 * menu. params is what Electron says about the place; correct(word) and
 * learn(word) are done when a person chooses them.
 */
function menuFor(params, { correct, learn }) {
    const { isEditable, misspelledWord, dictionarySuggestions = [], selectionText = '', editFlags = {} } = params;
    if (!isEditable) return selectionText.trim() ? [{ role: 'copy' }] : [];
    const spelling = !misspelledWord ? [] : [
        ...(dictionarySuggestions.length ? dictionarySuggestions.map((word) => ({ label: word, click: () => correct(word) }))
            : [{ label: 'No suggestions', enabled: false }]),
        { type: 'separator' },
        { label: 'Add to your words', click: () => learn(misspelledWord) },
        { type: 'separator' },
    ];
    return [...spelling, { role: 'cut', enabled: !!editFlags.canCut }, { role: 'copy', enabled: !!editFlags.canCopy },
        { role: 'paste', enabled: !!editFlags.canPaste }, { type: 'separator' }, { role: 'selectAll' }];
}

module.exports = { LANGUAGES, dictionaryOf, available, chosen, validChoice, validWord, menuFor };
