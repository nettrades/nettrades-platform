// =============================================================================
// FILE: launcher/test-e2e/chat-attachments.js
// PURPOSE:
//   Files that go with a question (#620, #296), in the real
//   Launcher page with a stand-in for the main process
//   (chat-stream-stub-preload.js). It checks:
//     - a model on this computer gets text that the NODE has read, and it is
//       saved with the chat; a picture asks first for the download that the model
//       needs for it (#933), and goes with the question then;
//     - a model that is chosen later sends none by accident;
//     - a picture becomes smaller, and keeps what only a PNG can have; text is
//       taken as it is, a document is read by the Coordinator;
//     - what can't be read is said, and the others stay;
//     - files that are dropped or pasted; removing one; files without words;
//     - a question that is changed has its files again, also from the
//       Coordinator; on this computer the chat goes on without them;
//     - names from elsewhere are never read as HTML.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:chat-attachments   (needs a display). SHOTS=/a/folder
//   keeps pictures.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const { app, open, finish } = require('./screen');

const EVIL = '<img src=x onerror="document.title=1">.txt';
const ONE = 'cnv_1';
const at = new Date().toISOString();
const kept = [{ id: ONE, workspace: 'wsp_home', title: 'Costs', changed_at: at, agents: false, messages: [
    { role: 'user', content: 'What does it cost?', number: 1, state: 'complete', created_at: at, files: ['offer.pdf'], inFiles: [{ name: 'offer.pdf', text: 'ten' }] },
    { role: 'assistant', content: 'Ten.', number: 2, state: 'complete', created_at: at, model: 'big-model' }] }];

app.whenReady().then(async () => {
    const checks = {};
    Object.assign(process.env, {
        NT_TEST_MODELS: '["known.gguf"]', NT_TEST_ORGANISATION: '["big-model"]', NT_TEST_KEPT: JSON.stringify(kept),
        NT_TEST_STREAMS: JSON.stringify([['Read.'], ['Again.'], ['One.'], ['Two.'], ['Three.'], ['Here.']]),
    });
    const p = await open('chat-stream-stub-preload.js');
    const { js, until } = p;
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await js('new Promise((r) => setTimeout(r, 400))');
        await p.win.webContents.capturePage();
        await js('new Promise((r) => setTimeout(r, 300))');
        fs.writeFileSync(`${process.env.SHOTS}/${name}.png`, (await p.win.webContents.capturePage()).toPNG());
    };
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const box = "document.getElementById('chat-input')";
    const menu = "document.getElementById('chat-model')";
    const click = (selector, words = '') => js(`[...document.querySelectorAll(${JSON.stringify(selector)})].find((b) => b.checkVisibility() && b.textContent.trim().startsWith(${JSON.stringify(words)})).click(); 0;`);
    const choose = (value) => js(`(() => { ${menu}.value = ${JSON.stringify(value)}; ${menu}.dispatchEvent(new Event('change')); })()`);
    const say = (text) => js(`(() => { ${box}.value = ${JSON.stringify(text)}; ${box}.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
    const calls = async (name) => (await js('window.__chatCalls()')).filter((c) => c.name === name).map((c) => c.args);
    const answered = async (words, result = {}) => {
        await until('an answer being written', "document.getElementById('chat-stop').style.display !== 'none'");
        await js(`window.__chatSend(9); window.__chatEnd(${JSON.stringify(result)}); 0;`);
        await until(`the answer ${words}`, `document.getElementById('chat-stop').style.display === 'none' && [...document.querySelectorAll('.message-assistant .message-text')].pop().textContent.includes(${JSON.stringify(words)})`);
    };
    const lastAsked = async () => (await calls('coordinatorChatStream')).pop()[1];
    const attached = () => js("[...document.querySelectorAll('.chat-attached li')].filter((l) => l.querySelector('button')).map((l) => l.querySelector('span').textContent)");
    const added = (n) => until(`${n} files`, `!document.querySelector('.chat-attached [role=status]') && document.querySelectorAll('.chat-attached button').length === ${n}`);
    // Files as a person has them: a wide picture with a see-through corner, a photo, text and documents.
    await js(`(() => {
        const draw = (w, h, type) => new Promise((done) => {
            const c = document.createElement('canvas');
            Object.assign(c, { width: w, height: h });
            const on = c.getContext('2d');
            on.fillStyle = '#0a0';
            on.fillRect(w / 2, 0, w / 2, h);
            c.toBlob(done, type);
        });
        window.files = async (...names) => {
            const all = new DataTransfer();
            for (const n of names) {
                const blob = n === 'wide.png' ? await draw(4096, 1024, 'image/png') : n === 'photo.webp' ? await draw(100, 50, 'image/webp') : n.endsWith('.bin') ? new Blob([new Uint8Array([0, 255, 1])]) : new Blob(['what is in ' + n]);
                all.items.add(new File([blob], n, { type: n === 'broken.heic' ? 'image/heic' : blob.type }));
            }
            return all;
        };
        window.add = async (...names) => { const pick = document.getElementById('chat-attach-files'); pick.files = (await files(...names)).files; pick.dispatchEvent(new Event('change')); };
        window.sized = (address) => new Promise((done) => { const i = new Image(); i.onload = () => { const c = document.createElement('canvas'); c.width = i.width; c.height = i.height; const on = c.getContext('2d'); on.drawImage(i, 0, 0); done([i.width, i.height, on.getImageData(0, 0, 1, 1).data[3]]); }; i.src = address; });
    })(); 0;`);

    // A model on this computer: the NODE reads the files, whatever they are.
    await until('the chat', "document.getElementById('chat-attach')");
    checks.alsoOnThisComputer = await js(`${menu}.value === 'node:known.gguf' && document.getElementById('chat-attach').checkVisibility()`);
    await js(`add('wide.png', 'lease.pdf', ${JSON.stringify(EVIL)}, 'bad.bin', 'long1.txt', 'long2.txt'); 0;`);
    await until('all were looked at', "document.body.textContent.includes(\"long2.txt can't be used\")");
    checks.theNodeReadsAllOfThem = same((await calls('nodeFileText')).map(([name]) => name), ['lease.pdf', EVIL, 'bad.bin', 'long1.txt', 'long2.txt']) && (await calls('organisationFileText')).length === 0;
    const toldHere = await js('document.body.textContent');
    checks.saysWhatItCannotRead = ["bad.bin can't be used: only PDF", "long2.txt can't be used: with the other files it is more than a model can read at once"].every((text) => toldHere.includes(text));

    // A picture waits until the model has what it needs for it. Nothing is downloaded without a yes.
    const warning = () => js("document.querySelector('.chat-attached .warn')?.textContent || ''");
    checks.aPictureAsksFirst = (await warning()).startsWith('Known 4B can look at pictures after one more download (641 MB).') && (await calls('nodeCatalogDownload')).length === 0;
    await say('What is it?');
    checks.andIsNotSent = (await calls('nodeChatStream')).length === 0;
    await picture('chat-picture-asks');
    await click('.chat-attached .warn button', 'Download 641 MB');
    await until('the download', "document.querySelector('.chat-attached .warn')?.textContent.includes('25 %')");
    checks.onceFromTheCatalogue = same(await calls('nodeCatalogDownload'), [['known:pictures', 'huggingface']]);
    await js("__chatEyes('done'); 0;");
    await until('the model that sees', "!document.querySelector('.chat-attached .warn')");
    await picture('chat-attached-here');
    await click('.chat-attached li:last-child button');
    await added(3);
    await say('When can I leave?');
    await answered('Read.');
    const sentHere = async () => (await calls('nodeChatStream')).pop()[1].messages;
    const [{ content: [words, seen], ...message }] = await sentHere();
    checks.theModelHereGetsTheirText = same(message, { role: 'user' }) && same(words, { type: 'text', text: `When can I leave?\n\nFile: lease.pdf\nin lease.pdf\n\nFile: ${EVIL}\nin ${EVIL}` });
    checks.andSeesThePicture = seen.type === 'image_url' && same(await js(`sized(${JSON.stringify(seen.image_url.url)})`), [1280, 320, 0]);
    checks.onlyTheirNamesAreShown = await js(`document.querySelector('.message-user .message-text').textContent === 'When can I leave?' && document.querySelector('.message-user .message-note').textContent === ${JSON.stringify(`With: wide.png, lease.pdf, ${EVIL}`)}`);
    // Saved with the chat, so it can go on later.
    await until('it is saved', 'window.__chatSaved()[0]?.messages.length === 2');
    await click('button', 'New chat');
    await click('.saved-open', 'When can');
    await until('the chat again', "document.querySelectorAll('.message').length === 2");
    await say('And in short?');
    await answered('Again.');
    checks.anOpenedChatStillHasThem = (await sentHere())[0].content[0].text.includes('in lease.pdf') && (await sentHere())[0].content[1].image_url.url === seen.image_url.url && (await sentHere()).length === 3;
    // From here on it can't see again, as another model.
    await js("__chatEyes(''); modelStore.refresh(); 0;");
    await until('the model that doesn\'t see', "state.chatModelList.models.every((m) => !m.vision)");
    await click('button', 'New chat');
    await until('its models', `[...${menu}.options].some((o) => o.value === 'org:')`);
    await choose('org:');
    checks.forTheOrganisation = await js("document.getElementById('chat-attach').checkVisibility()");

    // What can be read, and what can't.
    await js(`add('wide.png', 'photo.webp', ${JSON.stringify(EVIL)}, 'plan.pdf', 'bad.docx', 'program.bin', 'broken.heic'); 0;`);
    await added(4);
    checks.whatCanBeRead = same(await attached(), ['wide.png', 'photo.webp', EVIL, 'plan.pdf']);
    const told = await js("document.body.textContent");
    checks.saysWhatCannot = ["bad.docx can't be used: there is no text in it", "program.bin can't be used: only pictures", "broken.heic can't be used: this kind of picture", 'plan.pdf: no text on page 2.'].every((t) => told.includes(t));
    checks.documentsAreReadThere = same((await calls('organisationFileText')).map(([name]) => name), ['plan.pdf', 'bad.docx']);
    await picture('chat-attached');
    await click('.chat-attached li:last-child button');
    await added(3);

    // Another model is chosen meanwhile: nothing goes anywhere, and it says so.
    await choose('node:known.gguf');
    await say('Look');
    checks.neverToTheWrongPlace = (await calls('nodeChatStream')).length === 2 && await js("document.querySelector('.chat-attached .warn').checkVisibility() && !document.querySelector('.message')");
    await choose('org:');
    await say('Look at these');
    await answered('One.', { chat: { id: 'cnv_2', workspace: 'wsp_home', brought: 0, question: 1, answer: 2, kept: true } });
    const [{ content, files }] = (await lastAsked()).messages;
    checks.sendsThem = content === 'Look at these' && same(files.map((f) => f.name), ['wide.png', 'photo.webp', EVIL]) && files[2].text === `what is in ${EVIL}`;
    checks.aLargePictureIsSmaller = files[0].dataUrl.startsWith('data:image/png;') && same(await js(`sized(${JSON.stringify(files[0].dataUrl)})`), [2048, 512, 0]);
    checks.aPhotoIsAJpeg = files[1].dataUrl.startsWith('data:image/jpeg;') && same(await js(`sized(${JSON.stringify(files[1].dataUrl)})`), [100, 50, 255]);
    checks.namedUnderTheQuestion = await js(`document.querySelector('.message-user .message-note').textContent === ${JSON.stringify(`With: wide.png, photo.webp, ${EVIL}`)} && !document.querySelector('.chat-attached button')`);

    // Dropped and pasted, without any words.
    await js("files('a.txt').then((dataTransfer) => document.querySelector('.chat-talk').dispatchEvent(new DragEvent('drop', { dataTransfer, bubbles: true, cancelable: true }))); 0;");
    await added(1);
    await js(`files('wide.png').then((clipboardData) => ${box}.dispatchEvent(new ClipboardEvent('paste', { clipboardData, bubbles: true, cancelable: true }))); 0;`);
    await added(2);
    await say('');
    await answered('Two.', { chat: { id: 'cnv_2', workspace: 'wsp_home', brought: 0, question: 3, answer: 4, kept: true } });
    const second = (await lastAsked()).messages;
    checks.filesAreAQuestion = second.length === 3 && second[2].content === '' && same(second[2].files.map((f) => f.name), ['a.txt', 'wide.png']);
    checks.whatIsThereIsNotSentAgain = !second[0].files && second[0].number === 1;

    // A question of an older chat, in other words.
    await click('.chat-places button', 'Organisation');
    await click('.saved-open', 'Costs');
    await until('the chat', "document.querySelectorAll('.message').length === 2");
    await click('.message-user .message-action', 'Edit');
    await added(1);
    checks.itsFilesAreAsked = same(await calls('organisationChatFiles'), [[ONE, 1]]) && same(await attached(), ['offer.pdf']);
    await say('And with tax?');
    await answered('Three.', { chat: { id: ONE, workspace: 'wsp_home', brought: 0, question: 3, answer: 4, kept: true } });
    const changed = (await lastAsked()).messages;
    checks.changedWithItsFiles = changed.length === 1 && changed[0].content === 'And with tax?' && same(changed[0].files, [{ name: 'offer.pdf', text: 'ten' }]);

    // On this computer it goes on without them.
    await choose('node:known.gguf');
    await say('Thanks');
    await answered('Here.');
    const local = (await calls('nodeChatStream')).pop()[1].messages;
    checks.theFilesStayThere = same(local.map((m) => Object.keys(m).join()), ['role,content', 'role,content', 'role,content']) && await js("document.querySelector('.message-user .message-note').textContent === 'With: offer.pdf'");

    checks.nothingRuns = await js("document.title !== '1'");
    checks.noCspViolation = p.violations.length === 0;
    finish(checks, { violations: p.violations });
});
