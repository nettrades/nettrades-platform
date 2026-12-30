// =============================================================================
// FILE: launcher/test-e2e/documents.js
// PURPOSE:
//   Documents (#647) in the real Launcher page with a stand-in for the main
//   process (chat-stream-stub-preload.js). It checks:
//     - only a model that is made for tools offers them, off at first; the first
//       time, the person chooses files, and without one it stays off;
//     - an answer has its sources under it, and each opens its passage as plain
//       text; one whose document was removed says so;
//     - they are saved with the chat;
//     - Settings, Documents lists, adds, says what wasn't added, and removes;
//     - the model that finds by meaning comes only when the person presses, and
//       its line follows the download and the reading by itself.
//   Prints a JSON summary and exits 1 on any failure.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

const EVIL = '<img src=x onerror="document.title=1">';
const FIRST = '1'.padStart(32, '0');
process.env.NT_TEST_MODELS = JSON.stringify(['other.gguf', 'known.gguf']);
process.env.NT_TEST_PASSAGE = `The tenant can cancel\nthree months before. ${EVIL}\u202e`;
process.env.NT_TEST_DOCUMENTS = JSON.stringify([{ add: [] }, { add: ['lease.docx'] }, { add: ['handbook.md'], failed: [{ name: `scan${EVIL}.docx`, why: 'there is no text in it' }] }]);
const source = (number, name, heading) => ({ number, document: FIRST, name, passage: number, heading });
const searched = (text, sources) => ({ step: { tool: 'search_documents', path: '', text, ok: true, sources } });
process.env.NT_TEST_STREAMS = JSON.stringify([
    [searched('notice', [source(1, 'lease.docx', `Notice ${EVIL}`), source(2, 'lease.docx', 'Rent')]), 'Three months [1].'],
    [searched('zebra', []), 'I don\'t know.'],
    ['Hello.'],
]);

app.whenReady().then(async () => {
    const checks = {};
    const { win, js, until, violations } = await open('chat-stream-stub-preload.js');
    const show = (tab) => js(`switchTab('${tab}'); 0;`);
    const box = "document.getElementById('chat-documents')";
    const calls = (name) => js(`window.__chatCalls().filter((c) => c.name === '${name}').map((c) => c.args)`);
    const press = (selector) => js(`document.querySelector(${JSON.stringify(selector)}).click(); 0;`);
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await js('new Promise((r) => setTimeout(r, 400))');
        await win.webContents.capturePage();
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/${name}.png`, (await win.webContents.capturePage()).toPNG());
    };
    const model = (id) => js(`(() => { const s = document.getElementById('chat-model'); s.value = 'node:${id}'; s.dispatchEvent(new Event('change')); })()`);
    const ask = async (text, n) => {
        await js(`(() => { const b = document.getElementById('chat-input'); b.value = '${text}'; b.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
        await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
        await js('window.__chatSend(9); window.__chatEnd({}); 0;');
        await until('the answer', `document.querySelectorAll('.message-assistant').length === ${n} && document.getElementById('chat-stop').style.display === 'none'`);
    };
    const last = "[...document.querySelectorAll('.message-assistant')].at(-1)";

    await show('chat');
    await until('the models', "document.getElementById('chat-model')?.options.length === 2");
    checks.notForEveryModel = await js(`!${box}.checkVisibility()`);
    await model('known.gguf');
    checks.offAtFirst = await js(`${box}.checkVisibility() && !${box}.checked`);
    await js(`${box}.click(); 0;`);
    await until('the window for files', "window.__chatCalls().filter((c) => c.name === 'nodeDocumentsAdd').length === 1");
    await until('that it stays off', `!${box}.checked`);
    await js(`${box}.click(); 0;`);
    await until('that it is on', `${box}.checked && [...document.querySelectorAll('.chat-files button')].some((b) => b.checkVisibility() && b.textContent === '1 document')`);

    await ask('How long is the notice?', 1);
    checks.theStep = await js(`${last}.querySelector('.message-steps li').textContent`) === '📚 Searched your documents for “notice”';
    checks.onlyTheCited = await js(`[...${last}.querySelectorAll('.message-sources button')].map((b) => b.textContent)`).then((all) => JSON.stringify(all) === JSON.stringify([`[1] lease.docx, Notice ${EVIL}`]));
    await picture('documents-chat');
    await js(`${last}.querySelector('.message-sources button').click(); 0;`);
    await until('the passage', "document.querySelector('.passage-text')");
    checks.thePassage = await js("document.querySelector('.passage-text').textContent") === `The tenant can cancel\nthree months before. ${EVIL}⟦U+202E⟧`;
    checks.thePlace = JSON.stringify(await calls('nodeDocumentPassage')) === JSON.stringify([[FIRST, 1]]);
    await picture('documents-passage');
    await js('closeDialog(); 0;');
    await ask('And a zebra?', 2);
    checks.nothingFound = await js(`/and found nothing/.test(${last}.textContent) && !${last}.querySelector('.message-sources')`);
    checks.saved = await js("window.__chatCalls().filter((c) => c.name === 'nodeConversationSave').some((c) => JSON.stringify(c.args).includes('\"cited\":true'))");
    await js(`${box}.click(); 0;`);
    await ask('Hello', 3);
    checks.askedFor = JSON.stringify((await calls('nodeChatStream')).map(([, body]) => body.documents || null)) === '[true,true,null]';

    await show('documents');
    await until('the list', "document.querySelectorAll('[data-document]').length === 1");
    await press('#document-add');
    await until('what was not added', "document.getElementById('documents-failed')");
    checks.whatWasntAdded = await js("document.getElementById('documents-failed').textContent") === `scan${EVIL}.docx: there is no text in it`;
    await js('closeDialog(); 0;');
    await until('both', "document.querySelectorAll('[data-document]').length === 2");
    await picture('documents-list');
    const line = "document.getElementById('documents-meaning')";
    const lineSays = (words) => until(words, `${line}.textContent.includes(${JSON.stringify(words)})`);
    await lineSays('309.9 MB');
    checks.nothingByItself = (await calls('nodeMeaningGet')).length === 0;
    await js("window.__chatDocuments({ meaning: { state: 'absent', bytes: 309855456, waiting_passages: 3, why: 'no space left' } }); switchTab('general'); switchTab('documents'); 0;");
    await lineSays('no space left');
    checks.theOtherSite = await js(`[...${line}.querySelectorAll('[data-site]')].map((b) => b.dataset.site).join()`) === 'huggingface,modelscope';
    await js(`${line}.querySelector('[data-site="modelscope"]').click(); 0;`);
    await lineSays('154.9 MB of 309.9 MB');
    checks.theSite = JSON.stringify(await calls('nodeMeaningGet')) === '[["modelscope"]]';
    checks.howFar = await js(`${line}.querySelector('.meter').getAttribute('aria-valuenow')`) === '50';
    await picture('documents-meaning');
    await js("window.__chatDocuments({ meaning: { state: 'ready', bytes: 309855456, waiting_passages: 1200 } }); 0;");
    await lineSays('passages are left');
    await js("window.__chatDocuments({ meaning: { state: 'ready', bytes: 309855456, waiting_passages: 0 } }); 0;");
    await lineSays('On.');
    await js(`${line}.querySelector('button').click(); 0;`);
    await until('the question', "document.querySelector('.dialog .btn-danger')");
    await press('.dialog .btn-danger');
    await lineSays('Get it from');
    checks.meaningRemoved = (await calls('nodeMeaningRemove')).length === 1;
    await press(`[data-document="${FIRST}"] button`);
    await until('the question', "document.querySelector('.dialog .btn-danger')");
    await press('.dialog .btn-danger');
    await until('that it is gone', `!document.querySelector('[data-document="${FIRST}"]')`);
    checks.removed = JSON.stringify(await calls('nodeDocumentRemove')) === JSON.stringify([[FIRST]]);

    await show('chat');
    await until('the answer again', "document.querySelector('.message-sources button')");
    await press('.message-sources button');
    await until('that it is gone', "/isn't in your documents any more/.test(document.body.textContent)");
    checks.noEmptyPassage = await js("!document.querySelector('.passage-text')");

    await js("window.__chatDocuments({ available: false, why: 'your organisation has not allowed it' }); switchTab('documents'); 0;");
    await until('why not', "/your organisation has not allowed it/.test(document.getElementById('content').textContent)");
    checks.canStillRemove = await js("!document.getElementById('document-add') && !!document.querySelector('[data-document] button')");
    checks.nothingRuns = await js('document.title') !== '1';
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
