// =============================================================================
// FILE: launcher/main/spelling.js
// PURPOSE:
//   Checks the spelling of what a person writes, on this computer (#411).
//
//   Electron takes a dictionary from <userData>/Dictionaries when it is there,
//   and gets it from a server when it is not. Nothing may leave this computer
//   unless the person or the administrator chose it. So:
//     - every session starts with the checker off;
//     - the dictionary of a language is put in its place first, from the
//       Launcher itself, and only then is the language turned on;
//     - the address for downloads is one where nobody answers, on this
//       computer.
//   test-e2e/first-start-requests.js checks that a start contacts nothing,
//   test-e2e/spelling.js that a wrong word is found and corrected.
//
//   macOS has a checker of its own, which works on the computer and is set in
//   the system's settings.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { app, Menu, session } = require('electron');
const spelling = require('../spelling');
const { registerSafe, logInfo, logError } = require('./context');
const { readConfig, changeConfig } = require('./config');

const NOBODY = 'http://127.0.0.1:1/'; // this computer, where nothing listens
const bySystem = process.platform === 'darwin';

const shippedFolder = () => (app.isPackaged ? path.join(process.resourcesPath, 'dictionaries')
    : path.join(__dirname, '..', 'resources', 'dictionaries'));
const usedFolder = () => path.join(app.getPath('userData'), 'Dictionaries');
const filesIn = (folder) => (fs.existsSync(folder) ? fs.readdirSync(folder) : []);

/**
 * The download of a dictionary is already waiting when a session is handed to
 * us, and setSpellCheckerEnabled(false) or a window's "spellcheck: false" do
 * not stop it. An empty list of languages does.
 */
function turnOffSpellChecker(ses) {
    if (bySystem) return;
    ses.setSpellCheckerLanguages([]);
    ses.setSpellCheckerEnabled(false);
}

/** Puts the dictionaries of these languages in their place, and takes away those of an older Electron. */
function placeDictionaries(ids) {
    const from = shippedFolder();
    const to = usedFolder();
    const shipped = filesIn(from);
    fs.mkdirSync(to, { recursive: true });
    for (const file of filesIn(to)) {
        if (/\.bdic(\.new)?$/.test(file) && !shipped.includes(file)) fs.rmSync(path.join(to, file));
    }
    for (const id of ids) {
        const file = spelling.dictionaryOf(spelling.LANGUAGES.find((language) => language.id === id), shipped);
        const wanted = fs.readFileSync(path.join(from, file));
        const place = path.join(to, file);
        if (fs.existsSync(place) && fs.readFileSync(place).equals(wanted)) continue;
        fs.writeFileSync(`${place}.new`, wanted);
        fs.renameSync(`${place}.new`, place);
    }
}

/** Checks these languages from now on; [] turns the checker off. */
function check(ids) {
    const ses = session.defaultSession;
    if (!ids.length) { turnOffSpellChecker(ses); return; }
    placeDictionaries(ids);
    ses.setSpellCheckerDictionaryDownloadURL(NOBODY);
    ses.setSpellCheckerEnabled(true);
    ses.setSpellCheckerLanguages(ids);
}

const current = () => spelling.chosen(readConfig().spelling, app.getPreferredSystemLanguages(), filesIn(shippedFolder()));

/** At the start. When something is wrong, spelling isn't checked, and the Launcher works. */
function startSpelling() {
    if (bySystem) return;
    turnOffSpellChecker(session.defaultSession);
    try {
        const ids = current();
        check(ids);
        logInfo(`Spelling is checked in: ${ids.join(', ') || 'no language'}`);
    } catch (e) {
        turnOffSpellChecker(session.defaultSession);
        logError(`Spelling is not checked: ${e.message}`);
    }
}

/** The menu of the right mouse button: corrections, cut, copy and paste. */
function addContextMenu(window) {
    const wc = window.webContents;
    wc.on('context-menu', (_event, params) => {
        const items = spelling.menuFor(params, {
            correct: (word) => wc.replaceMisspelling(word),
            learn: (word) => wc.session.addWordToSpellCheckerDictionary(word),
        });
        if (items.length) Menu.buildFromTemplate(items).popup({ window });
    });
}

registerSafe('spelling-get', async () => {
    if (bySystem) return { success: true, bySystem: true, languages: [], words: [] };
    try {
        const on = current();
        const languages = spelling.available(filesIn(shippedFolder())).map(({ id, name }) => ({ id, name, on: on.includes(id) }));
        return { success: true, bySystem: false, languages, words: await session.defaultSession.listWordsInSpellCheckerDictionary() };
    } catch (e) {
        logError(`Reading the languages failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

registerSafe('spelling-set', (_, ids) => {
    if (bySystem || !spelling.validChoice(ids, filesIn(shippedFolder()))) return { success: false, error: 'the Launcher has no dictionary for this' };
    try {
        placeDictionaries(ids); // what can fail comes first: nothing is half changed
        changeConfig({ spelling: ids });
        check(ids);
        return { success: true };
    } catch (e) {
        logError(`Changing the languages failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

registerSafe('spelling-forget', (_, word) => {
    if (!spelling.validWord(word)) return { success: false, error: 'this is no word' };
    const done = session.defaultSession.removeWordFromSpellCheckerDictionary(word);
    return done ? { success: true } : { success: false, error: 'it is not among your words' };
});

module.exports = { turnOffSpellChecker, startSpelling, addContextMenu };
