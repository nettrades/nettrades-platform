// =============================================================================
// FILE: launcher/test-e2e/questions.js
// PURPOSE:
//   A change that waits for the person's yes or no (#645), in the real
//   Launcher page with a stand-in for the main process
//   (chat-stream-stub-preload.js). It checks:
//     - what is shown: the file, where it is, each line that goes or comes,
//       and letters that hide, all as plain text;
//     - it comes over every screen and dialog, and leaves the keyboard where
//       it is;
//     - a yes works only after a moment, and counts for the one that is shown;
//     - one question after another, and one that goes away by itself.
//   Prints a JSON summary and exits 1 on any failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

const EVIL = '<img src=x onerror="document.title=1">';
const lines = Array.from({ length: 30 }, (_, i) => `line ${i + 1}`);
const question = (letter, more) => ({ id: letter.repeat(32), caller: 'launcher', program: '', tool: 'write_file', until: '2026-12-30T16:05:00Z', new: false, runs: false,
    path: 'reports/plan.txt', place: '/home/me/reports/plan.txt', before: lines.join('\n'), after: lines.join('\n').replace('line 15', `line fifteen ${EVIL}\u202e`), ...more });
const first = question('a');
const second = question('b', { new: true, runs: true, program: `Editor ${EVIL}`, caller: '0123', path: 'reports/go.sh', place: '/home/me/reports/go.sh', before: '', after: 'echo hi' });
const third = question('f', { path: 'reports/empty.txt', before: 'x', after: '' });

const use = { server: 'notes', tool: 'add', title: `Add a line ${EVIL}`, description: 'Adds a line\nto your notes', arguments: '{\n  "text": "hi\u202e",\n  "n": 12345678901234567890\n}' };
const fourth = question('c', { kind: 'tool', tool: 'notes/add', use, path: '', place: '', before: '', after: '' });

app.whenReady().then(async () => {
    const checks = {};
    const { win, js, until, violations } = await open('chat-stream-stub-preload.js');
    const box = "document.querySelector('.questions')";
    const yes = "document.getElementById('question-yes')";
    const tell = (all) => js(`window.__questions(${JSON.stringify(all)}); 0;`);
    const answers = () => js("window.__chatCalls().filter((c) => c.name === 'nodeQuestionAnswer').map((c) => c.args.join(' '))");
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await js('new Promise((r) => setTimeout(r, 400))');
        await win.webContents.capturePage();
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/${name}.png`, (await win.webContents.capturePage()).toPNG());
    };

    await js("switchTab('chat'); 0;");
    await until('the chat', "document.getElementById('chat-input')");
    checks.nothingAtFirst = await js(`!${box}.checkVisibility()`);
    await js("document.getElementById('chat-input').focus(); 0;");
    await tell([first, second]);
    await until('the question', `${box}.checkVisibility()`);
    checks.whatItSays = await js(`/The model wants to change a file/.test(${box}.textContent) && /reports\\/plan\\.txt/.test(${box}.textContent) && /\\/home\\/me\\/reports\\/plan\\.txt/.test(${box}.textContent) && /1 more after this one/.test(${box}.textContent)`);
    checks.theLines = await js(`document.querySelector('.change-gone').lastChild.textContent + '|' + document.querySelector('.change-new').lastChild.textContent`) === `− line 15|+ line fifteen ${EVIL}⟦U+202E⟧`;
    checks.theRestIsCounted = await js("[...document.querySelectorAll('.change-skip')].map((e) => e.textContent).join('|')") === '12 lines stay as they are|13 lines stay as they are';
    checks.keyboardStays = await js("document.activeElement.id") === 'chat-input';
    checks.notAtOnce = await js(`${yes}.disabled && (${yes}.click(), true)`) && (await answers()).length === 0;
    await until('that it can be allowed', `!${yes}.disabled`);
    await picture('question');

    // More of the same news changes nothing; a dialog doesn't cover it.
    await tell([first, second]);
    checks.staysAsItIs = await js(`!${yes}.disabled`);
    await js("void askFirst('Other', 'text', 'OK'); 0;");
    checks.overADialog = await js(`(() => { const r = ${yes}.getBoundingClientRect(); return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === ${yes}; })()`);
    await js('closeDialog(); 0;');

    await js(`${yes}.click(); 0;`);
    await until('the second one', `/go\\.sh/.test(${box}.textContent)`);
    checks.secondWaitsToo = await js(`${yes}.disabled`);
    checks.whoAsks = await js(`${box}.querySelector('h2').textContent`) === `“Editor ${EVIL}”, a program on this computer, wants to make a file`;
    checks.warnsOfAProgram = await js(`/can run it as a program/.test(${box}.textContent)`);
    await picture('question-program');
    await js("document.getElementById('question-no').click(); 0;");
    await until('that it is gone', `!${box}.checkVisibility()`);
    checks.theAnswers = (await answers()).join('|') === `${first.id} true|${second.id} false`;

    // One that ends by itself, and one that isn't waiting any more.
    await tell([third]);
    await until('the third one', `/empty\\.txt/.test(${box}.textContent)`);
    checks.allTakenOut = await js("document.querySelector('.change-gone').lastChild.textContent === '− x' && !document.querySelector('.change-new')");
    await tell([]);
    checks.goesByItself = await js(`!${box}.checkVisibility()`);
    await tell([third]);
    await until('that it can be allowed', `!${yes}.disabled`);
    await js(`${yes}.click(); 0;`);
    await until('that it was too late', "/wasn't waiting any more/.test(document.querySelector('.toasts').textContent)");

    // A tool of a program (#646): its words, and what is sent to it, letter for letter.
    await tell([fourth]);
    await until('the tool', `/wants to use/.test(${box}.textContent)`);
    checks.whichTool = await js(`${box}.querySelector('h2').textContent`) === `The model wants to use “Add a line ${EVIL}” of notes`;
    checks.itsWords = await js(`/The program says about it: Adds a line\\nto your notes/.test(${box}.textContent)`);
    checks.whatIsSent = await js(`${box}.querySelector('pre').textContent`) === '{\n  "text": "hi⟦U+202E⟧",\n  "n": 12345678901234567890\n}';
    checks.onlyOnce = await js(`${yes}.textContent === 'Allow this once' && /nothing is done/.test(${box}.textContent)`);
    await picture('question-tool');
    await tell([{ ...fourth, id: 'd'.repeat(32), use: { ...use, arguments: '{}' } }]);
    await until('that nothing is sent', `/Nothing is sent with it/.test(${box}.textContent)`);

    // A change in a system of the organisation (#293): the record, and each field before and after.
    const fifth = { id: 'e'.repeat(32), kind: 'change', until: '2026-12-31T16:05:00Z', title: 'Change a lead', system: 'Our ERP', address: 'erp.example.org', record: { id: '7', name: `Office ${EVIL}` },
        fields: [{ name: 'name', old: 'Office', new: `New office ${EVIL}\u202e` }, { name: 'expected_revenue', old: 0, new: 5000 }, { name: 'deadline', old: null, new: '2027-02-28' }] };
    const cells = () => js(`[...${box}.querySelectorAll('tbody tr')].map((r) => [...r.children].map((c) => c.textContent).join(' > '))`);
    await tell([fifth]);
    await until('the change', `/wants to change something in Our ERP/.test(${box}.textContent)`);
    checks.whichRecord = await js(`${box}.textContent.includes('Change a lead: Office ${EVIL} (7)') && ${box}.textContent.includes('erp.example.org')`);
    checks.eachField = JSON.stringify(await cells()) === JSON.stringify([`Name > Office > New office ${EVIL}⟦U+202E⟧`, 'Expected revenue > 0 > 5000', 'Deadline > empty > 2027-02-28']);
    checks.noAnswerIsANo = await js(`${yes}.disabled && ${yes}.textContent === 'Allow this change' && /nothing is changed/.test(${box}.textContent)`);
    await picture('question-change');
    await tell([{ ...fifth, id: '1'.repeat(32), title: 'Add a lead', record: null, fields: [{ name: 'name', old: null, new: 'Chairs' }, { name: 'description', old: null, new: 'one\ntwo' }] }]);
    await until('a new one', `/Add a lead/.test(${box}.textContent)`);
    checks.aNewOneHasNoBefore = JSON.stringify(await cells()) === JSON.stringify(['Name > Chairs', 'Description > one\ntwo']);
    await picture('question-new');
    await tell([]);
    checks.nothingRuns = await js('document.title') !== '1';
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
