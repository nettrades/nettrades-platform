// =============================================================================
// FILE: launcher/test-e2e/spelling.js
// PURPOSE:
//   Checking spelling (#411) with Electron's real checker, in the real
//   Launcher page with a stand-in for the main process. main/spelling.js runs
//   as it does in the Launcher, with a profile of its own. It checks:
//     - a wrong word in the chat box is found, with the right correction;
//     - no dictionary is asked for from a server;
//     - a word that the person added counts as correct, until it is removed;
//     - with no language chosen, nothing is marked;
//     - Settings shows the languages and the words, and changes them.
//   Needs the dictionaries: npm run bundle:dictionaries
//   Prints a JSON summary and exits 1 on any failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { app, open, finish, wait } = require('./screen');

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-spelling-'));
app.setPath('userData', profile);
app.on('quit', () => {
    // Windows lets nobody delete the files of a program that still runs.
    try { fs.rmSync(profile, { recursive: true, force: true }); } catch (e) { console.error(`${profile} stays: ${e.code}`); }
});
app.getPreferredSystemLanguages = () => ['en-GB'];
process.env.NT_TEST_MODELS = JSON.stringify(['known.gguf']);

// The answers that main/spelling.js gives to the page, to call them here.
const context = require('../main/context');
const answers = {};
context.registerSafe = (name, answer) => { answers[name] = (...args) => answer({}, ...args); };
const { turnOffSpellChecker, startSpelling } = require('../main/spelling');

const asked = [];
app.on('session-created', (ses) => {
    turnOffSpellChecker(ses);
    for (const what of ['spellcheck-dictionary-download-begin', 'spellcheck-dictionary-download-failure']) ses.on(what, (_, language) => asked.push(`${what} ${language}`));
});

app.whenReady().then(async () => {
    const checks = {};
    startSpelling();
    const { win, js, until, violations } = await open('chat-stream-stub-preload.js', { prepare: (w) => w.show() });
    const ses = win.webContents.session;
    await until('the chat box', "document.getElementById('chat-input')");

    /** Writes in the chat box as a person does, and says what the checker thinks of the first word. */
    const look = async (text) => {
        await js("(() => { const b = document.getElementById('chat-input'); b.value = ''; b.focus(); })()");
        win.webContents.focus();
        for (const key of text) {
            for (const type of ['keyDown', 'char', 'keyUp']) win.webContents.sendInputEvent({ type, keyCode: key });
            await wait(5);
        }
        await until('the text', `document.getElementById('chat-input').value === ${JSON.stringify(text)}`);
        const { x, y } = await js("(() => { const r = document.getElementById('chat-input').getBoundingClientRect(); const s = getComputedStyle(document.getElementById('chat-input')); return { x: Math.round(r.x + parseFloat(s.paddingLeft) + 12), y: Math.round(r.y + parseFloat(s.paddingTop) + 10) }; })()");
        const menu = new Promise((resolve) => win.webContents.once('context-menu', (_, params) => resolve(params)));
        for (const type of ['mouseDown', 'mouseUp']) win.webContents.sendInputEvent({ type, button: 'right', x, y, clickCount: 1 });
        return menu;
    };
    /** Looks until the checker, which works beside the page, has come to this. */
    const becomes = async (text, expected) => {
        let last;
        for (const end = Date.now() + 15_000; Date.now() < end; await wait(150)) {
            last = await look(text);
            if (last.misspelledWord === expected) return last;
        }
        throw new Error(`the checker says "${last.misspelledWord}", not "${expected}"`);
    };

    checks.chosenByTheComputer = JSON.stringify(ses.getSpellCheckerLanguages()) === '["en-GB"]';
    checks.offersTheCorrection = (await becomes('recieve the end. ', 'recieve')).dictionarySuggestions.includes('receive');
    if (process.env.SHOTS) fs.writeFileSync(`${process.env.SHOTS}/spelling.png`, (await win.webContents.capturePage()).toPNG());
    checks.leavesRightWordsAlone = (await look('colour the end. ')).misspelledWord === '';

    // A word of one's own.
    ses.addWordToSpellCheckerDictionary('recieve');
    await becomes('recieve the end. ', '');
    checks.listsTheWord = JSON.stringify((await answers['spelling-get']()).words) === '["recieve"]';
    checks.removesTheWord = (await answers['spelling-forget']('recieve')).success && !(await answers['spelling-forget']('recieve')).success;
    await becomes('recieve the end. ', 'recieve');

    // Other languages, and none.
    checks.refusesWhatIsNotThere = !(await answers['spelling-set'](['de'])).success;
    checks.twoLanguages = (await answers['spelling-set'](['en-US', 'fr'])).success;
    await becomes('merci beaucoup. ', '');
    await becomes('colour the end. ', 'colour');
    checks.none = (await answers['spelling-set']([])).success && JSON.parse(fs.readFileSync(path.join(profile, 'config.json'), 'utf8')).spelling.length === 0;
    await becomes('recieve the end. ', '');
    checks.askedNobody = asked.length === 0;

    // Settings.
    await js("switchTab('settings'); 0;");
    await until('the languages', "document.querySelectorAll('#spelling input').length === 2");
    checks.showsWhatIsOn = await js("[...document.querySelectorAll('#spelling input')].map((i) => i.checked).join()") === 'true,false';
    await js("document.querySelector('#spelling input[value=nl]').click(); document.querySelector('#own-words button').click(); 0;");
    await until('that both are asked for', "JSON.stringify(window.__chatCalls().filter((c) => /^spelling(Set|Forget)$/.test(c.name)).map((c) => c.args[0])) === '[[\"en-GB\",\"nl\"],\"Nettrades\"]'");
    checks.noCspViolation = violations.length === 0;
    if (process.env.SHOTS) { await wait(400); fs.writeFileSync(`${process.env.SHOTS}/spelling-settings.png`, (await win.webContents.capturePage()).toPNG()); }
    finish(checks, { asked, violations });
});
