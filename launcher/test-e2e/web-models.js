// =============================================================================
// FILE: launcher/test-e2e/web-models.js
// PURPOSE:
//   The models on the server (#617, models-admin.js) in a real window of the
//   console: a download that is paused, fails, goes on and is complete, a model
//   that is deleted, and one that is searched for. The server's visits come when the test says so.
//
//   Run: npm run test:web-models   (needs a display). test/screens.test.js runs
//   it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const server = require('./models-stand-in')(EVIL);
const NODES = [{ node_id: 'w1', hostname: 'desk', role: 'rpc_worker', is_healthy: true, vram_total_mb: 16384 }];

function answer({ method, pathname, body, json }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    if (pathname === '/admin/api/coordinator/nodes') return json({ nodes: NODES });
    if (!pathname.startsWith('/admin/api/coordinator/model-store')) return false;
    return json(...server.answer(method, body));
}

app.whenReady().then(async () => {
    const site = await webApp({ '/admin': ['admin.html', { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=store`);
    const box = "document.querySelector('.models-admin')";
    const labelled = (text) => `[...${box}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(text)})`;
    const press = (what) => p.js(`${what}.click(); 0;`);
    const says = (text) => `${box}?.textContent.includes(${JSON.stringify(text)})`;
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 900))');
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };
    const last = () => JSON.stringify(server.asked.at(-1));

    await p.until('the models', `${says('team/own<img')} && ${says('Small 4B (Q4_K_M)')}`);
    checks.saysWhoUsesIt = await p.js(says('Used by the cluster office <img') + " && " + says("the server's own engine"));
    checks.oneInUseStays = await p.js(`[...${box}.querySelectorAll('button')].filter((b) => b.textContent === 'Delete').length === 1`);
    checks.saysWhereItFits = await p.js(`${says('fits one of your GPU workers')} && ${says('needs 138.0 GB; your GPU workers have 17.2 GB together')}`);
    checks.noRoomNoButton = await p.js(`${says('No room on the disk')} && [...${box}.querySelectorAll('button')].filter((b) => b.textContent === 'Download').length === 1`);
    await picture('models.png');

    await press(labelled('Download'));
    await p.until('that it waits', `${says('It downloads Small 4B')} && ${says('The server comes for it within a minute.')}`);
    checks.asksForThatModel = last() === JSON.stringify(['POST', { what: 'get', model: 'small' }]);
    checks.oneOrderAtATime = await p.js(`!${labelled('Download')} && !${labelled('Delete')}`);
    server.come({ bytes: 0.9e9, speed: 30e6 });
    await p.until('how far it is', `${says('900 MB of 2.7 GB · 30 MB/s · about 1 min left')} && ${box}.querySelector('progress').value === 33`);
    await picture('models-downloading.png');
    await press(labelled('Pause'));
    await p.until('that it waits', says('The download is paused'));
    server.come();
    await p.until('that it is paused', says('⏸️ Paused: Small 4B'));
    await press(labelled('Go on'));
    await p.until('that it waits', says('The download goes on'));
    server.come({ state: 'failed', code: 'away', detail: 'modelscope: timed out' });
    await p.until('why it failed', `${says('Neither Hugging Face nor ModelScope could be reached')} && ${says('modelscope: timed out')}`);
    await press(labelled('Go on'));
    await p.until('that it waits', says('The download goes on'));
    server.come({ state: 'runs', code: null, detail: '', bytes: 2e9 });
    await p.until('that it goes on', says('2.0 GB of 2.7 GB'));
    server.come('done');
    await p.until('that it is there', `${says('✅ checked: Small 4B')} && !${box}.querySelector('progress')`);

    // Deleting asks first, and says when a model can't be fetched again.
    await press(labelled('Delete'));
    checks.deletingAsksFirst = await p.js(`${says('can\'t be downloaded here again')} && document.activeElement === ${labelled('Keep it')}`);
    await press(labelled('Keep it'));
    await press(labelled('Delete'));
    await press(labelled('Delete it'));
    await p.until('that it waits', says('It deletes'));
    checks.deletesThatFile = server.asked.at(-1)[1].model.startsWith('team/own<img');
    server.come();
    await p.until('that it is deleted', `${says('.gguf is deleted.')} && ![...${box}.querySelectorAll('li')].some((l) => l.textContent.startsWith('team/own'))`);
    checks.isText = await p.js("document.title !== 'owned' && !document.querySelector('.models-admin img')");

    // Another model: words, one of the models found, one of its versions.
    const search = async (words) => {
        await p.js(`${box}.querySelector('input[type="search"]').value = ${JSON.stringify(words)}; 0;`);
        await press(labelled('Search'));
        await p.until('that it searches', says(`It searches for “${words}”`));
    };
    checks.saysWhereTheWordsGo = await p.js(says('Hugging Face (United States)'));
    await search('nothing');
    checks.oneSearchAtATime = await p.js(`${labelled('Search')}.disabled`);
    server.come();
    await p.until('that there is none', says('Nothing found for “nothing”'));
    await search('found');
    checks.sendsOnlyTheWords = last() === JSON.stringify(['POST', { what: 'search', words: 'found' }]);
    server.come();
    await p.until('what was found', `${says('example/Found<img')} && ${says('12,345 downloads · licence mit<img')}`);
    await picture('models-found.png');
    await press(labelled('Show versions'));
    await p.until('that it looks', says('It looks at example/Found<img'));
    server.come();
    await p.until('the versions', `${says('found-small<img')} && ${says('Licence: mit')}`);
    checks.versionsSayWhatIsPossible = await p.js(`${says('No room on the disk')} && ${says('A file with this name is on the server')} && ${says('fits one of your GPU workers')}`);
    await picture('models-versions.png');
    await press(labelled('Back to the list'));
    await p.until('the list again', says('12,345 downloads'));
    await press(labelled('Show versions'));
    await p.until('that it looks', says('It looks at example/Found<img'));
    server.come();
    await p.until('the versions', says('found-small<img'));
    await press(`[...${box}.querySelectorAll('li')].find((l) => l.textContent.startsWith('found-small')).querySelector('button')`);
    await p.until('that it waits', says('It downloads example/Found<img'));
    checks.asksForThatVersion = server.asked.at(-1)[1].model.startsWith('example/Found<img') && server.asked.at(-1)[1].model.endsWith('.gguf');
    server.come({ bytes: 1e9 });
    await p.until('how far it is', `${box}.querySelector('progress') !== null`);
    checks.foundIsText = await p.js("document.title !== 'owned' && !document.querySelector('.models-admin img')");

    // Who may only look has no buttons.
    server.now.may_change = false;
    const q = await visit(`${site.base}/admin?tab=store`);
    await q.until('the models', says('used.gguf'));
    checks.onlyLooking = await q.js(`[...${box}.querySelectorAll('button')].every((b) => b.closest('[hidden]'))`);

    checks.pagesFollowThePolicy = p.violations.length + q.violations.length === 0;
    finish(checks, { violations: [...p.violations, ...q.violations] });
});
