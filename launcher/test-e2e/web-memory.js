// =============================================================================
// FILE: launcher/test-e2e/web-memory.js
// PURPOSE:
//   What the assistant remembers about a person (#282, memory.js) in a real
//   window of the chat. It checks that nothing is there until the organisation
//   allows it; that a person turns it on, adds, changes, deletes, brings from
//   another assistant and forgets everything, after being asked; that a
//   question asks for the memory only when it is on; and that an answer says
//   what was used, but not what was forgotten since.
//
//   Run: npm run test:web-memory   (needs a display).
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
const CONVERSATION = `cnv_${'1'.repeat(26)}`;
const id = (n) => `mem_${String(n).padStart(26, '0')}`;

const memory = { allowed: false, wanted: false, memories: [] };
const sent = []; // [method, path, body] about the memory
const questions = [];
let number = 0;
let made = 0;

function aboutMemory(method, where, body) {
    if (method !== 'GET') sent.push([method, where, body]);
    const one = memory.memories.find((m) => `/${m.memory_id}` === where);
    const add = (text) => { memory.memories.push({ memory_id: id(made += 1), text, source: 'person', created_at: '2026-12-30T10:00:00Z' }); return id(made); };
    if (where === '/choice') { memory.wanted = body.wanted; return [null, 204]; }
    if (where === '/upload') { add('From elsewhere'); return [{ added: 1, known: 2, full: 0, too_long: 1, too_long_begin: [`Long ${EVIL}`], most: 200, longest: 500 }]; }
    if (method === 'POST') return [{ memory_id: add(body.text) }, 201];
    if (method === 'PUT') { one.text = body.text; return [null, 204]; }
    if (method === 'DELETE') { memory.memories = one ? memory.memories.filter((m) => m !== one) : []; return one ? [null, 204] : [{ deleted: 1 }]; }
    return [{ ...memory, on: memory.allowed && memory.wanted, most: 200 }];
}

function answer({ method, url, pathname, body, json, stream, res }) {
    if (pathname === '/ui/experts/identity/me') return json({ workspaces: { [WS]: 'member' }, workspace_names: { [WS]: 'Default' }, default_workspace_id: WS });
    if (pathname === '/ui/health') return json({ status: 'ok' });
    if (pathname === '/ui/models') return json({ default_model: 'acme', data: [{ id: 'acme' }] });
    if (pathname.startsWith('/ui/conversations/memories')) {
        const [data, status = 200] = aboutMemory(method, url.slice('/ui/conversations/memories'.length), body ? JSON.parse(body) : undefined);
        if (status !== 204) return json(data, status);
        res.writeHead(204);
        return res.end();
    }
    if (pathname === '/ui/conversations/conversations') return method === 'POST' ? json({ conversation_id: CONVERSATION, workspace_id: WS }, 201) : json({ conversations: [], next: null });
    if (pathname === '/ui/conversations/conversations/rules') return json({ workspaces: [], reads_others: false });
    if (pathname === '/ui/chat') {
        const asked = JSON.parse(body);
        questions.push(asked);
        number += 2;
        const about = { conversation: { id: CONVERSATION, question: number - 1, answer: number, kept: true }, ...(asked.memory && { memories: memory.memories.map((m) => m.memory_id) }) };
        stream().write(`data: ${JSON.stringify({ choices: [], nettrades: about })}\n\n`);
        res.write(`data: ${JSON.stringify({ model: 'acme', choices: [{ delta: { content: 'Yes.' }, finish_reason: 'stop' }] })}\n\n`);
        return res.end('data: [DONE]\n\n');
    }
    return false;
}

app.whenReady().then(async () => {
    const site = await webApp({ '/chat': ['index.html', { user_name: 'Mia' }] }, answer);
    const checks = {};
    const violations = [];
    const dialog = "document.querySelector('.memory-dialog')";
    const entry = "document.getElementById('memory-open')";
    const open = async () => {
        const p = await visit(`${site.base}/chat`);
        await p.until('the page', "document.getElementById('model-select').options.length > 0 && document.getElementById('status-text').textContent === 'Online'");
        const button = (text, where = dialog) => `[...${where}.querySelectorAll('button')].findLast((b) => b.textContent === ${JSON.stringify(text)})`;
        const says = `${dialog}.querySelector('.memory-status').textContent`;
        return {
            ...p,
            says,
            press: (text, where) => p.js(`${button(text, where)}.click(); 0;`),
            type: (where, text) => p.js(`${where}.value = ${JSON.stringify(text)}; 0;`),
            texts: () => p.js(`[...${dialog}.querySelectorAll('.memory-list li > span')].map((x) => x.textContent).join('|')`),
            ask: async (text) => {
                const before = await p.js("document.querySelectorAll('.message.assistant .message-meta').length");
                await p.js(`document.getElementById('message-input').value = ${JSON.stringify(text)}; document.getElementById('send-btn').click(); 0;`);
                await p.until('the answer', `document.querySelectorAll('.message.assistant .message-meta').length === ${before + 1} && document.getElementById('send-btn').title === 'Send'`);
            },
        };
    };
    const last = () => JSON.stringify(sent.at(-1));

    // The organisation doesn't allow it: there is nothing to see.
    let p = await open();
    checks.nothingUntilItIsAllowed = await p.js(`${entry}.hidden`);
    await p.ask('Hello?');
    checks.notAskedFor = !('memory' in questions[0]);
    violations.push(...p.violations);

    // Allowed: the person turns it on.
    memory.allowed = true;
    p = await open();
    checks.offAtFirst = await p.js(`!${entry}.hidden`);
    await p.js(`${entry}.click(); 0;`);
    const first = `${dialog}.querySelector('form input')`;
    const tick = `${dialog}.querySelector('.memory-switch input')`;
    checks.onlyTheSwitch = await p.js(`!${tick}.checked && ${dialog}.querySelector('form').hidden && ${dialog}.querySelector('details').hidden`);
    await p.js(`${tick}.click(); 0;`);
    await p.until('that it is on', `${p.says}.startsWith('It is used in your answers') && !${dialog}.querySelector('form').hidden`);
    checks.turnsItOn = last() === '["PUT","/choice",{"wanted":true}]';
    await p.type(first, `I work in metres ${EVIL}`);
    await p.press('Remember');
    await p.until('that it is there', `${p.says} === 'Remembered.' && ${dialog}.querySelectorAll('.memory-list li > span').length === 1 && !${first}.value`);
    checks.isText = await p.texts() === `I work in metres ${EVIL}` && await p.js("document.title !== 'owned' && !document.querySelector('.memory-list img')");
    await p.press('Change');
    await p.type(`${dialog}.querySelector('.memory-list input')`, 'I work in feet');
    await p.press('Save');
    await p.until('the new words', `${p.says} === 'Saved.'`);
    checks.changes = last() === `["PUT","/${id(1)}",{"text":"I work in feet"}]` && await p.texts() === 'I work in feet';

    // From another assistant.
    await p.js(`${dialog}.querySelector('details').open = true; 0;`);
    await p.type(`${dialog}.querySelector('textarea')`, '- From elsewhere');
    await p.press('Add all');
    await p.until('what became of it', `${p.says}.startsWith('1 was added. 2 were there already. 1 is longer than 500 characters.')`);
    checks.uploads = last() === '["POST","/upload",{"content":"- From elsewhere"}]' && await p.js(`!${dialog}.querySelector('textarea').value && !${dialog}.querySelector('img')`);
    if (process.env.SHOTS) {
        await p.js('new Promise((r) => setTimeout(r, 900))');
        await p.win.webContents.capturePage(); // the first one can be older than the page
        fs.writeFileSync(path.join(process.env.SHOTS, 'memory.png'), (await p.win.webContents.capturePage()).toPNG());
    }
    await p.press('Close');
    checks.closes = await p.js(`!${dialog}?.open`);

    // In an answer.
    await p.ask('How long is it?');
    checks.askedFor = questions.at(-1).memory === true;
    const used = "document.querySelector('.memory-used')";
    checks.theAnswerSaysSo = await p.js(`${used}.querySelector('summary').textContent === '🧠 The model knew 2 things from your memory'`);
    memory.memories.pop(); // forgotten in another window
    await p.js(`${used}.open = true; 0;`);
    await p.until('what it knew', `${used}.querySelectorAll('li').length === 2`);
    checks.notWhatIsForgotten = await p.js(`${used}.querySelector('ul').textContent === 'I work in feet1 was forgotten since.'`);
    if (process.env.SHOTS) fs.writeFileSync(path.join(process.env.SHOTS, 'memory-used.png'), (await p.win.webContents.capturePage()).toPNG());

    // From a question, with the conversation that it was said in.
    await p.js("document.querySelector('.message.user [title=\"Remember this\"]').click(); 0;");
    checks.fillsItIn = await p.js(`${first}.value === 'How long is it?'`);
    await p.press('Remember');
    await p.until('that it is there', `${p.says} === 'Remembered.'`);
    checks.saysWhereItIsFrom = last() === `["POST","",{"text":"How long is it?","conversation_id":"${CONVERSATION}"}]`;

    // Everything, after being asked.
    const count = sent.length;
    const question = "document.querySelector('.chat-dialog:not(.memory-dialog)')";
    await p.press('Forget everything…');
    await p.until('the question', `!!${question}`);
    checks.asksFirst = sent.length === count && await p.js(`${question}.textContent.includes('Delete 2 memories')`);
    await p.press('Forget everything', question);
    await p.until('that nothing is left', `${p.says} === 'Everything is forgotten.' && ${dialog}.querySelector('.memory-none')`);
    checks.forgetsEverything = last() === '["DELETE","?all=true",null]' || last() === '["DELETE","?all=true"]';
    violations.push(...p.violations);

    // The organisation stopped it: what is left can only be deleted.
    memory.memories = [{ memory_id: id(9), text: 'Left over' }];
    memory.allowed = false;
    p = await open();
    await p.js(`${entry}.click(); 0;`);
    checks.stoppedByTheOrganisation = await p.js(`${dialog}.textContent.includes('doesn’t allow a memory') && ${dialog}.querySelector('.memory-switch').hidden && ${dialog}.querySelector('form').hidden && ![...${dialog}.querySelectorAll('button')].some((b) => b.textContent === 'Change')`);
    await p.press('Delete');
    await p.until('that it is gone', `${p.says} === 'Deleted.' && !${dialog}.querySelector('.memory-list li')`);
    checks.stillDeletes = last().startsWith(`["DELETE","/${id(9)}"`);
    violations.push(...p.violations);
    checks.pagesFollowThePolicy = violations.length === 0;
    finish(checks, { violations });
});
