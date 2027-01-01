// =============================================================================
// FILE: launcher/test-e2e/web-diagnosis.js
// PURPOSE:
//   The Diagnosis page (#891, diagnosis-admin.js) in a real window of the
//   console: what doesn't work stands first with what to do, the connected
//   systems are tested again, more detail is switched on, an auditor only
//   reads, and the Coordinator is away.
//
//   Run: npm run test:web-diagnosis   (needs a display). test/screens.test.js
//   runs it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const stand = require('./diagnosis-stand-in')(EVIL);
let away = false;

function answer({ method, pathname, body, json }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    const at = pathname.replace('/admin/api/coordinator', '');
    if (!at.startsWith('/diagnosis')) return false;
    return away ? json({ detail: 'Asking the Coordinator failed' }, 502) : json(...stand.answer(method, at, body));
}

app.whenReady().then(async () => {
    const site = await webApp({ '/admin': ['admin.html', { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=diagnosis`);
    const box = "document.querySelector('.diagnosis-admin')";
    const says = (text) => `${box}?.textContent.includes(${JSON.stringify(text)})`;
    const button = (text) => `[...${box}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(text)})`;
    const row = (id) => `${box}.querySelector('[data-check=${JSON.stringify(id)}]')`;
    const press = (what) => p.js(`${what}.click(); 0;`);
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 900))');
        await p.win.webContents.capturePage();
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };

    await p.until('the checks', says('2 don\'t work, and 1 works with a limit.'));
    const order = await p.js(`[...${box}.querySelectorAll('[data-check]')].map((li) => li.dataset.check)`);
    checks.whatFailsIsFirst = order.join() === 'server.programs,connections,server.services,coordinator.database,models,mail';
    checks.oneCauseIsOneLine = await p.js(`!${row('server.backups')} && ${row('server.programs')}.textContent.includes('nobody can say how these are: Backups.')`);
    checks.saysWhatToDo = await p.js(`${row('server.programs')}.textContent.includes('What to do: On the server, run: systemctl') && ${row('connections')}.textContent.includes('Give it a new key under Connections.')`);
    checks.saysWhatItMeans = await p.js(`${row('connections')}.textContent.includes('What it means: Without Connected systems')`);
    checks.saysWhen = await p.js(`${row('connections')}.textContent.includes('Checked 2 hours ago')`);
    checks.saysHowManyMore = await p.js(`/and 1.020 more/.test(${row('connections')}.textContent)`);
    checks.servicesHaveTheirNames = await p.js(`${row('server.services')}.textContent.includes("Speech to text: It doesn't answer.")`);
    checks.whatWorksIsFolded = await p.js(`[...${box}.querySelectorAll('details')].map((d) => [d.open, d.querySelector('summary').textContent]).join('|') === "false,What works (2)|false,What isn't used here (1)"`);
    checks.openingOnlyReads = stand.asked.length === 0;
    checks.noTechnicalAnswer = await p.js(`!${says('HTTP 401')} && !${says('server.programs')}`);
    await picture('diagnosis.png');

    // More detail, for developers. What is open stays open.
    await press(`${box}.querySelector('details summary')`);
    await press(button('More detail for an hour'));
    await p.until('more detail', `${says('switched on by Ada <img')} && ${says('postgres 16.9')} && ${says('server.programs · 12 ms')}`);
    checks.technicalAnswer = await p.js(`${row('connections')}.querySelector('code').textContent.includes('HTTP 401 <img')`);
    checks.staysOpen = await p.js(`${box}.querySelector('details[data-part="What works"]').open`);
    await picture('diagnosis-detail.png');
    await press(button('Less detail'));
    await p.until('less detail', `!${says('server.programs · 12 ms')}`);

    // The connected systems are tested, and the page looks until that is done.
    await press(button('Check now'));
    await p.until('that it looks', says('The connected systems are tested…'));
    checks.onceAtATime = await p.js(`!${button('Check now')}`);
    stand.done();
    await p.until('the new result', `${says('1 doesn\'t work, and 1 works with a limit.')} && !!${button('Check now')}`);
    checks.asked = JSON.stringify(stand.asked) === JSON.stringify([
        ['PUT', '/diagnosis/details', { on: true }], ['PUT', '/diagnosis/details', { on: false }], ['POST', '/diagnosis/checks', null],
    ]);
    checks.isText = await p.js(`document.title !== 'owned' && !${box}.querySelector('img')`);

    // An auditor only reads.
    stand.now.may_change = false;
    const q = await visit(`${site.base}/admin?tab=diagnosis`);
    await q.until('the checks', says('Programs on the server'));
    checks.onlyReading = await q.js(`${box}.querySelectorAll('button').length === 0`);

    // Nobody can look from here when the Coordinator itself is away.
    away = true;
    const r = await visit(`${site.base}/admin?tab=diagnosis`);
    await r.until('where to look instead', says('run this on its server: ./scripts/nettrades doctor'));
    away = false;
    await r.js(`${button('Look again')}.click(); 0;`);
    await r.until('the checks again', says('Programs on the server'));
    checks.looksAgain = true;

    const violations = [...p.violations, ...q.violations, ...r.violations];
    checks.pagesFollowThePolicy = violations.length === 0;
    finish(checks, { violations });
});
