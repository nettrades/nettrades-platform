// =============================================================================
// FILE: launcher/test-e2e/web-projects.js
// PURPOSE:
//   Projects (#281, projects.js) in a real window of the chat. It checks that:
//     - a person makes a project, adds a document and a colleague to it, and
//       begins a chat in it, which the Coordinator hears of;
//     - the chat says which project it is in, can be taken out of it, and put
//       into another one from the list;
//     - somebody else changing the project first is said, and nothing is lost;
//     - a member isn't offered what only a manager may do, and can leave;
//     - whoever was taken out is told so in the chat;
//     - an administrator sees which projects nobody manages, and takes one over;
//     - names are shown as text, and it fits a phone.
//
//   Run: npm run test:web-projects   (needs a display).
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
const prj = (n) => `prj_${String(n).padStart(26, '0')}`;
const prn = (n) => `prn_${String(n).padStart(26, '0')}`;
const cnv = (n) => `cnv_${String(n).padStart(26, '0')}`;
const [ME, ADA, BEN] = [prn(1), prn(2), prn(3)];
const PEOPLE = { [ME]: 'Mia', [ADA]: `Ada ${EVIL}`, [BEN]: 'Ben' };

// What the Coordinator has. members: ID of a person -> their role.
let projects = [{ project_id: prj(1), name: `Hers ${EVIL}`, about: `About ${EVIL}`, instructions: `Be kind ${EVIL}`, version: 1, members: { [ADA]: 'manager', [ME]: 'member' } }];
let unmanaged = [{ project_id: prj(8), name: 'Left alone', created_at: '2026-12-01T10:00:00Z', members: 2 }];
const documents = []; // of all projects
const conversations = [{ conversation_id: cnv(1), title: 'Before', workspace_id: WS, project_id: null, agents: false }];
const sent = []; // [method, where, body] that changes a project or where a chat is
const questions = [];
let refuse = null; // [status, detail] for the next change

function ofProjects(method, where, body) {
    const url = new URL(where, 'http://x');
    const [, id, what, who] = /^\/?(prj_\w+|without-manager)?(?:\/(members|people))?(?:\/(prn_\w+))?$/.exec(url.pathname);
    if (method !== 'GET') {
        sent.push([method, where, body]);
        if (refuse) { const [status, detail] = refuse; refuse = null; return [{ detail }, status]; }
    }
    if (id === 'without-manager') return [{ projects: unmanaged }];
    if (!id && method === 'POST') {
        projects.unshift({ ...body, project_id: prj(2), version: 1, members: { [ME]: 'manager' } });
        return [{ project_id: prj(2), version: 1 }, 201];
    }
    const forMe = ({ members, ...p }) => ({ ...p, role: members[ME] });
    if (!id) return [{ projects: projects.filter((p) => p.members[ME]).map(forMe).map(({ instructions: _, ...p }) => p), next: null }];
    if (what === 'members' && who && unmanaged[0]?.project_id === id) { // an administrator takes it over
        projects.push({ project_id: id, name: unmanaged[0].name, about: '', instructions: '', version: 1, members: { [BEN]: 'member', [who]: body.role } });
        unmanaged = [];
        return [null, 204];
    }
    const p = projects.find((x) => x.project_id === id && x.members[ME]);
    if (!p) return [{ detail: 'no such project' }, 404];
    if (what === 'people') return [{ people: Object.entries(PEOPLE).filter(([n, name]) => !p.members[n] && name.toLowerCase().includes(url.searchParams.get('text').toLowerCase())).map(([principal_id, name]) => ({ principal_id, name })) }];
    if (what === 'members' && method === 'GET') return [{ members: Object.entries(p.members).map(([principal_id, role]) => ({ principal_id, role, name: PEOPLE[principal_id], closed: principal_id === BEN })) }];
    if (what === 'members') { if (method === 'PUT') p.members[who] = body.role; else delete p.members[who]; return [null, 204]; }
    if (method === 'DELETE') { projects = projects.filter((x) => x !== p); return [null, 204]; }
    if (method === 'PUT') { Object.assign(p, body, { version: p.version + 1 }); return [{ project_id: id, version: p.version }]; }
    return [forMe(p)];
}

function answer({ method, url, pathname, body, json, stream, res }) {
    const say = ([data, status = 200]) => {
        if (status !== 204) return json(data, status);
        res.writeHead(204);
        return res.end();
    };
    const { searchParams } = new URL(url, 'http://x');
    if (pathname === '/ui/experts/identity/me') return json({ principal_id: ME, workspaces: { [WS]: 'member' }, workspace_names: { [WS]: 'Default' }, default_workspace_id: WS });
    if (pathname === '/ui/health') return json({ status: 'ok' });
    if (pathname === '/ui/models') return json({ default_model: 'acme', data: [{ id: 'acme' }] });
    if (pathname.startsWith('/ui/conversations/projects')) return say(ofProjects(method, url.slice('/ui/conversations/projects'.length), body ? JSON.parse(body) : undefined));
    if (pathname === '/ui/documents/documents') return json({ documents: documents.filter((d) => d.project === searchParams.get('project')), next: null });
    if (pathname === '/ui/documents/upload') {
        documents.push({ project: searchParams.get('project'), file_id: `fil_${documents.length}`, name: searchParams.get('name'), size: 2000, state: 'ready', without_text: 0, created_at: '2026-12-31T10:00:00Z', created_by_name: 'Mia' });
        return json({ file_id: 'fil_0' }, 201);
    }
    if (pathname === '/ui/conversations/conversations') {
        const wanted = searchParams.get('project');
        if (method === 'GET') return json({ conversations: conversations.filter((c) => !wanted || c.project_id === wanted), next: null });
        const { project = null } = JSON.parse(body);
        conversations.unshift({ conversation_id: cnv(conversations.length + 1), title: 'When do we move?', workspace_id: WS, project_id: project, agents: false });
        return json(conversations[0], 201);
    }
    if (pathname === '/ui/conversations/conversations/rules') return json({ workspaces: [], reads_others: false });
    const chat = /^\/ui\/conversations\/conversations\/(cnv_\d+)(\/project)?$/.exec(pathname);
    if (chat?.[2]) {
        const { project } = JSON.parse(body);
        sent.push([method, chat[1], project]);
        conversations.find((c) => c.conversation_id === chat[1]).project_id = project;
        return say([null, 204]);
    }
    if (chat) return json({ title: conversations.find((c) => c.conversation_id === chat[1]).title, earlier: false, agents: false, messages: [{ number: 1, role: 'user', content: 'Hi', state: 'complete' }, { number: 2, parent: 1, role: 'assistant', content: 'Hello', state: 'complete' }] });
    if (pathname === '/ui/chat') {
        const asked = JSON.parse(body);
        questions.push(asked);
        const about = { id: asked.conversation.id, question: 10 * questions.length + 1, answer: 10 * questions.length + 2, kept: true };
        const p = projects.find((x) => x.project_id === conversations.find((c) => c.conversation_id === asked.conversation.id).project_id);
        if (p && !p.members[ME]) return json({ error: { message: 'no such project', code: 'project_not_found' }, nettrades: { conversation: about } }, 404);
        stream().write(`data: ${JSON.stringify({ choices: [], nettrades: { conversation: about } })}\n\n`);
        res.write(`data: ${JSON.stringify({ model: 'acme', choices: [{ delta: { content: 'In June.' }, finish_reason: 'stop' }] })}\n\n`);
        return res.end('data: [DONE]\n\n');
    }
    return false;
}

app.whenReady().then(async () => {
    const site = await webApp({ '/chat': ['index.html', { user_name: 'Mia' }], '/admin-chat': ['index.html', { user_name: 'Mia', is_admin: 'yes' }] }, answer);
    const checks = {};
    const violations = [];
    const dialog = "document.querySelector('.projects-dialog')";
    const says = `${dialog}.querySelector('.assistants-status').textContent`;
    const chip = "document.getElementById('project-here')";
    const field = (label) => `[...${dialog}.querySelectorAll('form label')].find((l) => l.textContent.startsWith(${JSON.stringify(label)})).querySelector('input, textarea')`;
    const harmless = "document.title !== 'owned' && !document.querySelector('dialog img, #project-here img, .conv-item img')";
    let p;
    const open = async (where = '/chat') => {
        p = await visit(`${site.base}${where}`);
        await p.until('the page', "document.getElementById('model-select').options.length > 0 && document.getElementById('status-text').textContent === 'Online'");
    };
    const labels = (where) => `[...${where}.querySelectorAll('button')].map((b) => b.getAttribute('aria-label') || b.textContent)`;
    const press = async (text, where = dialog) => {
        await p.until(`the button ${text}`, `${where} && ${labels(where)}.includes(${JSON.stringify(text)})`);
        await p.js(`[...${where}.querySelectorAll('button')].findLast((b) => (b.getAttribute('aria-label') || b.textContent) === ${JSON.stringify(text)}).click(); 0;`);
    };
    const type = (label, text) => p.js(`${field(label)}.value = ${JSON.stringify(text)}; 0;`);
    const list = async () => {
        await p.js("document.getElementById('projects-open').click(); 0;");
        await p.until('the list', `${dialog}?.querySelectorAll('.assistants-list li').length > 0`);
    };
    const sure = async (text) => {
        const question = "document.querySelector('.chat-dialog:not(.projects-dialog)')";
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
    const is = (...what) => last() === JSON.stringify(what);

    // Making one.
    await open();
    checks.noProjectAtFirst = await p.js(`${chip}.hidden && ${chip}.offsetHeight === 0`);
    await list();
    checks.notForAdministrators = await p.js(`!${dialog}.textContent.includes('Without a manager')`);
    await press('Make a project');
    const says1 = { name: 'New office', about: 'We move in June', instructions: 'Answer with dates.\nBe brief.' };
    await type('Name', says1.name);
    await type('What it is about', says1.about);
    await type('Instructions', says1.instructions);
    await picture('project-new.png');
    await press('Save');
    await p.until('that it is there', `${says}.startsWith('It is there.') && ${dialog}.querySelectorAll('.projects-people li').length === 1`);
    checks.makesOne = is('POST', '', says1);
    checks.saysWhatIsMissing = await p.js(`['There are no documents in this project yet.', 'You have no chats in it yet.', 'Mia (you)'].every((t) => ${dialog}.textContent.includes(t))`);

    // Its document.
    await p.js(`(() => {
        const files = new DataTransfer();
        files.items.add(new File(['Hello'], 'Budget.txt'));
        ${dialog}.querySelector('.documents-drop').dispatchEvent(new DragEvent('drop', { dataTransfer: files, cancelable: true }));
    })(); 0;`);
    await p.until('the document', `${dialog}.querySelector('tbody tr')?.textContent.includes('Budget.txt')`);
    checks.theDocumentIsTheProjects = documents[0].project === prj(2);

    // Its people.
    const find = (text) => p.js(`(() => { const s = ${dialog}.querySelector('input[type=search]'); s.value = '${text}'; s.dispatchEvent(new Event('input')); })(); 0;`);
    await find('zzz');
    await p.until('that nobody was found', `${dialog}.querySelector('.projects-found').textContent.startsWith('Nobody else')`);
    await find('ada');
    await p.until('a colleague', `${dialog}.querySelectorAll('.projects-found button').length === 1`);
    await p.js(`${dialog}.querySelector('.projects-found button').click(); 0;`);
    await p.until('that she is in it', `${dialog}.querySelectorAll('.projects-people li').length === 2`);
    checks.addsAColleague = is('PUT', `/${prj(2)}/members/${ADA}`, { role: 'member' });
    checks.namesAreText = await p.js(harmless);
    await picture('project.png');
    await press(`Make ${PEOPLE[ADA]} a manager`);
    await p.until('that she manages it', `${dialog}.textContent.includes('Manages the project') && ${labels(dialog)}.includes(${JSON.stringify(`Make ${PEOPLE[ADA]} a member`)})`);
    checks.namesAManager = is('PUT', `/${prj(2)}/members/${ADA}`, { role: 'manager' });
    await press(`Take out ${PEOPLE[ADA]}`);
    checks.asksBeforeTakingOut = (await sure('Take out')).includes("can't open it");
    await p.until('that she is out', `${dialog}.querySelectorAll('.projects-people li').length === 1`);
    checks.takesOut = is('DELETE', `/${prj(2)}/members/${ADA}`, undefined);

    // Two people change it at the same time.
    await press('Change');
    await type('Instructions', 'Answer with names.');
    refuse = [409, 'somebody changed this project in the meantime'];
    await press('Save');
    await p.until('why not', `${says} === 'Not done: somebody changed this project in the meantime.'`);
    checks.nothingIsLost = await p.js(`${field('Instructions')}.value === 'Answer with names.'`);
    await press('Save');
    await p.until('that it is saved', `${says}.startsWith('Saved.')`);
    checks.changes = is('PUT', `/${prj(2)}`, { ...says1, instructions: 'Answer with names.', version: 1 });

    // A chat in it.
    await press('New chat in this project');
    await p.until('a new chat in it', `!${dialog} && !${chip}.hidden && ${chip}.textContent.includes('📁 New office')`);
    await ask('When do we move?');
    checks.theChatIsInIt = conversations[0].project_id === prj(2) && await p.js(`!${chip}.hidden`);
    await picture('project-chat.png');
    await p.js("(() => { const m = document.getElementById('model-select'); m.value = 'agents'; m.dispatchEvent(new Event('change')); })(); 0;");
    checks.saysThatAgentsDontUseIt = await p.js(`${chip}.textContent.includes("the agents don't use it yet")`);
    await p.js("(() => { const m = document.getElementById('model-select'); m.value = ''; m.dispatchEvent(new Event('change')); })(); 0;");
    await press('Take this chat out of New office', chip);
    await p.until('that it is out', `${chip}.hidden`);
    checks.takenOut = is('PUT', cnv(2), null);

    // An earlier chat goes into it, and is found there.
    const chat = "[...document.querySelectorAll('.conv-item')].find((c) => c.textContent.includes('Before'))";
    await press('More about Before', "document.getElementById('conversations')");
    await press('Project…', chat);
    const choice = "document.querySelector('.projects-choose')";
    await p.until('the projects', `${choice}?.querySelectorAll('option').length === 3`);
    checks.saysThatItStaysPrivate = await p.js(`${choice}.textContent.includes('Only you can read the chat') && ${choice}.querySelector('select').value === '' && ${harmless}`);
    await p.js(`${choice}.querySelector('select').value = '${prj(2)}'; 0;`);
    await press('Save', choice);
    await p.until('that it is closed', `!${choice}`);
    checks.putIntoIt = is('PUT', cnv(1), prj(2));
    await list();
    await press('Open New office');
    await press('Before');
    await p.until('that chat', `!${dialog} && document.querySelectorAll('.message').length === 2 && ${chip}.textContent.includes('New office')`);
    checks.opensAChatOfIt = true;

    // Taken out by somebody else meanwhile.
    const mine = projects.find((x) => x.project_id === prj(2));
    mine.members = { [ADA]: 'manager' };
    await ask('And now?');
    checks.saysThatTheyAreOut = await p.js("document.querySelector('.message.assistant:last-child .note').textContent.includes('Press ✕')");
    violations.push(...p.violations);
    p.win.destroy();
    await open();
    await p.js(`${chat}.click(); 0;`);
    await p.until('the chat again', `${chip}.textContent.includes("aren't in any more")`);
    checks.saysSoLater = true;

    // A member.
    await list();
    await press(`Open ${projects.find((x) => x.project_id === prj(1)).name}`);
    await p.until('its people', `${dialog}.querySelectorAll('.projects-people li').length === 2`);
    checks.onlyWhatAMemberMay = await p.js(`(() => { const all = ${labels(dialog)}; return all.includes('Leave the project') && !all.some((b) => /^(Change|Delete|Take out|Make )/.test(b)) && !${dialog}.querySelector('input[type=search]'); })()`);
    checks.readsTheInstructions = await p.js(`${dialog}.querySelector('.projects-instructions').textContent.startsWith('Be kind') && ${harmless}`);
    p.win.setContentSize(390, 780);
    await p.until('the narrow page', 'innerWidth < 500');
    checks.fitsAPhone = await p.js(`document.documentElement.scrollWidth <= innerWidth && ${dialog}.scrollWidth <= ${dialog}.clientWidth`);
    await picture('project-narrow.png');
    await press('Leave the project');
    checks.asksBeforeLeaving = (await sure('Leave')).includes('You keep your chats');
    await p.until('that they left', `${says} === 'You left the project.' && ${dialog}.textContent.includes('You are in no project')`);
    checks.leaves = is('DELETE', `/${prj(1)}/members/${ME}`, undefined);
    violations.push(...p.violations);
    p.win.destroy();

    // An administrator.
    await open('/admin-chat');
    await list();
    await p.until('those without a manager', `${dialog}.textContent.includes('Left alone')`);
    checks.onlyHowMany = await p.js(`${dialog}.textContent.includes('2 members') && !${labels(dialog)}.includes('Open Left alone')`);
    await press('Manage Left alone');
    await p.until('it', `${says}.startsWith('You manage it now.') && ${dialog}.querySelectorAll('.projects-people li').length === 2`);
    checks.takesItOver = is('PUT', `/${prj(8)}/members/${ME}`, { role: 'manager' });
    checks.saysWhoseAccountIsClosed = await p.js(`${dialog}.textContent.includes('the account is closed')`);
    await press('Delete');
    checks.asksBeforeDeleting = (await sure('Delete')).includes("can't be brought back");
    await p.until('that it is deleted', `${says} === 'Deleted.'`);
    checks.deletes = is('DELETE', `/${prj(8)}`, undefined);
    violations.push(...p.violations);
    checks.pagesFollowThePolicy = violations.length === 0;
    finish(checks, { violations });
});
