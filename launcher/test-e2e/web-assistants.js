// =============================================================================
// FILE: launcher/test-e2e/web-assistants.js
// PURPOSE:
//   The assistants that people build (#288, assistants.js) in a real window of
//   the chat. It checks that a person builds one, uses it, changes it, goes
//   back to an earlier version, shares and deletes it after being asked; that a
//   question names it until the person goes on without it; that a colleague's one
//   can only be used, or saved as a file; that a file is added only after the
//   person has seen what is in it; and that a conversation goes on with the one it
//   was with.
//
//   Run: npm run test:web-assistants   (needs a display).
//   test/screens.test.js runs it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const WS = `wsp_${'7'.repeat(26)}`;
const id = (n) => `ast_${String(n).padStart(26, '0')}`;
const file = (n) => `fil_${String(n).padStart(26, '0')}`;

const HERS = { assistant_id: id(9), name: `Hers ${EVIL}`, about: `Helps ${EVIL}`, starters: [`Begin ${EVIL}`], model: null, shared: 'workspace', mine: false, owner_name: `Ada ${EVIL}` };
let all = [HERS];
const kept = new Map(); // ID of one's own -> its versions
const sent = []; // [method, path, body] about the assistants
const questions = [];
const conversations = [];
let number = 0;
let failing = null; // what the next question is answered with

const KEY = 'AB12-CD34';
const PACKED = { assistant: { name: `Packed ${EVIL}`, about: `For ${EVIL}`, instructions: `Say ${EVIL}`, starters: ['Go'], model: 'huge' }, documents: 'chosen', key: KEY, from_here: false };
const files = []; // [path, body] of what was sent as a file

function studio(method, where, body) {
    if (method !== 'GET') sent.push([method, where, body]);
    const [, one, more = '', version] = /^(?:\/(ast_\w+))?(?:\/(versions|sharing)(?:\/(\d+)\/restore)?)?/.exec(where.split('?')[0]);
    const a = all.find((x) => x.assistant_id === one);
    const versions = kept.get(one);
    const put = (definition) => { versions.push(definition); Object.assign(a, definition); return [{ assistant_id: one, version: versions.length }]; };
    if (!one && method === 'POST') {
        const made = { ...body, assistant_id: id(all.length), shared: 'private', mine: true, owner_name: 'Mia' };
        all.unshift(made);
        kept.set(made.assistant_id, [body]);
        return [{ assistant_id: made.assistant_id, version: 1 }, 201];
    }
    if (!one) return [{ assistants: all, next: null }];
    if (more === 'sharing') { a.shared = body.shared; return [null, 204]; }
    if (method === 'DELETE') { all = all.filter((x) => x !== a); return [null, 204]; }
    if (version) return put(versions[version - 1]);
    if (more) return [{ versions: versions.map((_, n) => ({ version: n + 1, made_at: '2026-12-30T10:00:00Z' })).reverse() }];
    if (method === 'PUT') return put(body);
    return [{ ...a, ...versions.at(-1), version: versions.length, latest: versions.length }];
}

function answer({ method, url, pathname, body, json, stream, res }) {
    if (pathname === '/ui/experts/identity/me') return json({ workspaces: { [WS]: 'member' }, workspace_names: { [WS]: 'Default' }, default_workspace_id: WS });
    if (pathname === '/ui/health') return json({ status: 'ok' });
    if (pathname === '/ui/models') return json({ default_model: 'acme', data: [{ id: 'acme' }, { id: 'small' }] });
    if (pathname === '/ui/documents/documents') return json({ documents: [{ file_id: file(1), name: `Handbook ${EVIL}` }, { file_id: file(2), name: 'Prices' }], next: null });
    if (pathname.endsWith('/file')) {
        res.writeHead(200, { 'content-type': 'application/zip', 'content-disposition': 'attachment; filename="hers.nettrades.zip"', 'x-nettrades-key': KEY });
        return res.end('PK');
    }
    if (pathname.includes('/from-file')) {
        files.push([url.split('/from-file')[1], String(body)]);
        if (String(body) === 'broken') return json({ detail: 'this file was changed after it was saved' }, 422);
        if (pathname.endsWith('/look')) return json(PACKED);
        all.unshift({ ...PACKED.assistant, assistant_id: id(5), shared: 'private', mine: true, owner_name: 'Mia' });
        return json({ assistant_id: id(5), version: 1 }, 201);
    }
    if (pathname.startsWith('/ui/conversations/studio/assistants')) {
        const [data, status = 200] = studio(method, url.slice('/ui/conversations/studio/assistants'.length), body ? JSON.parse(body) : undefined);
        if (status !== 204) return json(data, status);
        res.writeHead(204);
        return res.end();
    }
    if (pathname === '/ui/conversations/conversations') {
        if (method === 'GET') return json({ conversations, next: null });
        return json({ conversation_id: `cnv_${String(number).padStart(26, '1')}`, workspace_id: WS }, 201);
    }
    if (pathname === '/ui/conversations/conversations/rules') return json({ workspaces: [], reads_others: false });
    if (/^\/ui\/conversations\/conversations\/cnv_/.test(pathname)) {
        const said = { id: HERS.assistant_id, version: 4, name: HERS.name };
        return json({ title: 'Before', earlier: false, agents: false, messages: [{ number: 1, role: 'user', content: 'Hi', state: 'complete' }, { number: 2, parent: 1, role: 'assistant', content: 'Hello', state: 'complete', assistant: said }] });
    }
    if (pathname === '/ui/chat') {
        const asked = JSON.parse(body);
        questions.push(asked);
        number += 2;
        if (failing) {
            const said = failing;
            failing = null;
            return json({ error: said, nettrades: { conversation: { id: asked.conversation.id, question: number - 1, answer: number } } }, 404);
        }
        const a = all.find((x) => x.assistant_id === asked.assistant);
        const about = { conversation: { id: asked.conversation?.id, question: number - 1, answer: number, kept: true }, ...(a && { assistant: { id: a.assistant_id, version: 1, name: a.name } }) };
        stream().write(`data: ${JSON.stringify({ choices: [], nettrades: about })}\n\n`);
        res.write(`data: ${JSON.stringify({ model: 'acme', choices: [{ delta: { content: 'Yes.' }, finish_reason: 'stop' }] })}\n\n`);
        return res.end('data: [DONE]\n\n');
    }
    return false;
}

app.whenReady().then(async () => {
    const site = await webApp({ '/chat': ['index.html', { user_name: 'Mia' }] }, answer);
    const checks = {};
    const dialog = "document.querySelector('.assistants-dialog')";
    const says = `${dialog}.querySelector('.assistants-status').textContent`;
    const chip = "document.getElementById('assistant-asked')";
    const field = (label) => `[...${dialog}.querySelectorAll('form label')].find((l) => l.textContent.startsWith(${JSON.stringify(label)})).querySelector('input, textarea, select')`;
    let p;
    const open = async () => {
        p = await visit(`${site.base}/chat`);
        await p.until('the page', "document.getElementById('model-select').options.length > 0 && document.getElementById('status-text').textContent === 'Online'");
    };
    const press = (text, where = dialog) => p.js(`[...${where}.querySelectorAll('button')].findLast((b) => (b.getAttribute('aria-label') || b.textContent) === ${JSON.stringify(text)}).click(); 0;`);
    const type = (label, text) => p.js(`${field(label)}.value = ${JSON.stringify(text)}; ${field(label)}.dispatchEvent(new Event('change')); 0;`);
    const list = async () => {
        await p.js("document.getElementById('assistants-open').click(); 0;");
        await p.until('the list', `${dialog}?.querySelectorAll('.assistants-list li').length > 0`);
    };
    const sure = async (text) => {
        const question = "document.querySelector('.chat-dialog:not(.assistants-dialog)')";
        await p.until('the question', `!!${question}`);
        const asks = await p.js(`${question}.textContent`);
        await press(text, question);
        return asks;
    };
    const ask = async (text) => {
        const before = await p.js("document.querySelectorAll('.message.assistant').length");
        await p.js(`document.getElementById('message-input').value = ${JSON.stringify(text)}; document.getElementById('send-btn').click(); 0;`);
        await p.until('the answer', `document.querySelectorAll('.message.assistant').length === ${before + 1} && document.getElementById('send-btn').title === 'Send'`);
    };
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 600))');
        for (let i = 0; i < 2; i += 1) { // the first ones can be older than the page
            await p.win.webContents.capturePage();
            await p.js('new Promise((r) => setTimeout(r, 200))');
        }
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };
    const last = () => JSON.stringify(sent.at(-1));

    // A colleague's: to use, not to change.
    await open();
    checks.anEmptyChatIsAsBefore = await p.js(`${chip}.hidden && document.querySelector('#empty-state h2').textContent === 'How can I help today?'`);
    await list();
    checks.onlyToUse = await p.js(`[...${dialog}.querySelectorAll('.assistants-do button')].map((b) => b.textContent).join() === 'Use,Save as a file' && ${dialog}.textContent.includes('Shared by Ada')`);

    // Building one.
    await press('Build an assistant');
    await p.until('the form', `!!${dialog}.querySelector('form')`);
    const definition = { name: 'Letters', about: 'Writes letters', instructions: 'Be friendly.\nBe brief.', starters: ['Write a reminder', 'Write an offer'], model: 'small', documents: { file_ids: [file(2)] } };
    await type('Name', definition.name);
    await type('What it is for', definition.about);
    await type('Instructions', definition.instructions);
    await type('Questions to begin with', `${definition.starters.join('\n')}\n\n`);
    await type('Model', definition.model);
    await type('Answers from documents', 'some');
    await p.until('the documents', `${dialog}.querySelectorAll('.assistants-documents label').length === 2`);
    await press('Save');
    await p.until('that one has to be chosen', `${says}.startsWith('Choose at least one document')`);
    checks.nothingHalfDone = sent.length === 0;
    await p.js(`${dialog}.querySelectorAll('.assistants-documents input')[1].click(); 0;`);
    await picture('assistant-build.png');
    await press('Save');
    await p.until('that it is built', `${says} === 'It is built. Only you see it until you share it.' && ${dialog}.querySelectorAll('.assistants-list li').length === 2`);
    checks.builds = last() === JSON.stringify(['POST', '', definition]);
    await picture('assistants.png');

    // Using it.
    await press('Use Letters');
    // The browser tells the page a moment later that a dialog was closed.
    await p.until('a new chat with it', `!${dialog} && !${chip}.hidden && ${chip}.textContent.includes('Letters') && document.querySelector('#empty-state h2').textContent === 'Letters'`);
    checks.aNewChatWithIt = true;
    await picture('assistant-use.png');
    await p.js("document.querySelector('.chips button').click(); 0;");
    checks.beginsWithAQuestion = await p.js("document.getElementById('message-input').value === 'Write a reminder'");
    await ask('Write a reminder');
    checks.asksIt = questions.at(-1).assistant === id(1);
    checks.theAnswerNamesIt = await p.js("document.querySelector('.message.assistant .role').textContent === '🧩 Letters'");
    failing = { message: 'no such assistant', code: 'assistant_not_found' };
    await ask('And now?');
    checks.saysThatItIsGone = questions.at(-1).assistant === id(1) && await p.js("document.querySelector('.message.assistant:last-child .note').textContent.includes('Press ✕')");
    checks.stillWithIt = await p.js(`!${chip}.hidden`);
    await press('Go on without Letters', chip);
    await ask('Alone?');
    checks.withoutIt = !('assistant' in questions.at(-1)) && await p.js(`${chip}.hidden`);

    // Changing it, and going back.
    await list();
    await press('Change Letters');
    await p.until('the form', `${dialog}.querySelector('form') && ${field('Name')}.value === 'Letters'`);
    await p.until('its document', `${dialog}.querySelectorAll('.assistants-documents label').length === 2`);
    checks.isAsItWas = await p.js(`${field('Instructions')}.value === ${JSON.stringify(definition.instructions)} && ${field('Model')}.value === 'small' && ${dialog}.querySelectorAll('.assistants-documents input')[1].checked`);
    await type('Instructions', 'Be formal.');
    await press('Save');
    await p.until('that it is saved', `${says} === 'Saved as version 2.'`);
    checks.changes = last() === JSON.stringify(['PUT', `/${id(1)}`, { ...definition, instructions: 'Be formal.', version: 1 }]);
    await press('Change Letters');
    await p.until('the form', `${dialog}.querySelector('details') && ${field('Instructions')}.value === 'Be formal.'`);
    await p.js(`${dialog}.querySelector('details').open = true; 0;`);
    await p.until('the versions', `${dialog}.querySelectorAll('details li').length === 2`);
    await press('Go back to version 1');
    await p.until('that it is as before', `${says}.startsWith('It is as it was in version 1 again')`);
    checks.goesBack = last() === JSON.stringify(['POST', `/${id(1)}/versions/1/restore`, { version: 2 }]) && await p.js(`${field('Instructions')}.value.startsWith('Be friendly')`);
    await press('Back');
    await p.until('the list', `${dialog}.querySelectorAll('.assistants-list li').length === 2`);

    // Sharing and deleting, after being asked.
    const before = sent.length;
    await press('Share Letters');
    checks.saysWhatSharingMeans = (await sure('Share')).includes('read its instructions') && sent.length === before;
    await p.until('that it is shared', `${says} === 'Everybody in this workspace can use it now.'`);
    checks.shares = last() === JSON.stringify(['PUT', `/${id(1)}/sharing`, { shared: 'workspace' }]);
    await p.until('the list', `${dialog}.querySelectorAll('.assistants-list li').length === 2`);
    await press('Delete Letters');
    checks.asksBeforeDeleting = (await sure('Delete')).includes("can't be brought back");
    await p.until('that it is deleted', `${says} === 'Deleted.' && ${dialog}.querySelectorAll('.assistants-list li').length === 1`);

    // As a file, and from one.
    await p.js("window.savedAs = ''; HTMLAnchorElement.prototype.click = function () { window.savedAs = this.download; }; 0;");
    await press(`Save ${HERS.name} as a file`);
    await p.until('that it is saved', `${says}.startsWith('Saved as hers.nettrades.zip')`);
    checks.savesAsAFile = await p.js(`window.savedAs === 'hers.nettrades.zip' && ${says}.includes('${KEY}')`);
    const give = (text) => p.js(`HTMLInputElement.prototype.click = function () { const t = new DataTransfer(); t.items.add(new File([${JSON.stringify(text)}], 'a.zip')); this.files = t.files; this.dispatchEvent(new Event('change')); }; 0;`);
    await give('broken');
    await press('Add from a file');
    await p.until('why it is refused', `${says} === 'Not done: this file was changed after it was saved.'`);
    await give('fine');
    await press('Add from a file');
    await p.until('what is in it', `!!${dialog}.querySelector('.assistants-look')`);
    checks.showsWhatIsInAFile = await p.js(`['Say <', "It isn't offered here", 'choose yours', 'another Coordinator', '${KEY}'].every((t) => ${dialog}.textContent.includes(t)) && !${dialog}.querySelector('img')`) && files.length === 2;
    await picture('assistant-from-file.png');
    await press('Add it');
    await p.until('that it is added', `${says}.startsWith('It is added') && ${dialog}.querySelectorAll('.assistants-list li').length === 2`);
    checks.addsIt = JSON.stringify(files.at(-1)) === JSON.stringify(['?keep_model=false', 'fine']);
    checks.isText = await p.js(`document.title !== 'owned' && !${dialog}.querySelector('img')`);
    const violations = [...p.violations];

    // A conversation from before goes on with the one it was with.
    conversations.push({ conversation_id: `cnv_${'2'.repeat(26)}`, title: 'Before', workspace_id: WS, agents: false });
    await open();
    await p.until('the conversation', `document.querySelectorAll('.message').length === 2 && !${chip}.hidden`);
    await ask('More?');
    checks.goesOnWithIt = questions.at(-1).assistant === HERS.assistant_id && await p.js("document.title !== 'owned' && !document.querySelector('.message img, #assistant-asked img')");
    violations.push(...p.violations);
    checks.pagesFollowThePolicy = violations.length === 0;
    finish(checks, { violations });
});
