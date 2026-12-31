// =============================================================================
// FILE: launcher/test-e2e/web-backups.js
// PURPOSE:
//   The backups (#636, backups-admin.js) in a real window of the console: a
//   backup now, an order that is taken back, a place that doesn't work at first,
//   and its end. The server's visits come when the test says so.
//
//   Run: npm run test:web-backups   (needs a display). test/screens.test.js runs
//   it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const server = require('./backups-stand-in')(EVIL);

function answer({ method, pathname, body, json }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    if (pathname.startsWith('/admin/api/coordinator/recovery-kit')) return json(server.kit());
    if (!pathname.startsWith('/admin/api/coordinator/backups')) return false;
    return json(...server.answer(method, body));
}

app.whenReady().then(async () => {
    const site = await webApp({ '/admin': ['admin.html', { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=backup`);
    const box = "document.querySelector('.backups-admin')";
    const labelled = (text) => `[...${box}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(text)})`;
    const field = (label, tag = 'input') => `[...${box}.querySelectorAll('.connections-field')].find((f) => f.textContent.startsWith(${JSON.stringify(label)})).querySelector('${tag}')`;
    const press = (what) => p.js(`${what}.click(); 0;`);
    const type = (what, text) => p.js(`${what}.value = ${JSON.stringify(text)}; ${what}.dispatchEvent(new Event('change')); 0;`);
    const says = (text) => `${box}?.textContent.includes(${JSON.stringify(text)})`;
    const harmless = "document.title !== 'owned' && !document.querySelector('.backups-admin img')";
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 900))');
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };
    const last = () => JSON.stringify(server.asked.at(-1));

    await p.until('the last backup', `${says('✅ Last backup: ')} && ${says('1.4 GB')} && ${says('The next one is made on ')}`);
    checks.saysWhatIsMissing = await p.js(says('Backups are only on the server itself. If it is lost, they are lost too.'));
    checks.namesTheWayBack = await p.js(says('./scripts/restore.sh /home/ada/.nettrades/backups/nettrades-backup-1 <img'));
    checks.listIsText = await p.js(harmless);
    await p.until('the recovery kit', says('It holds the key files as they are.'));
    checks.aGoodKitAsksForNothing = await p.js(`!${says('./scripts/recovery-kit.sh create')}`);
    await picture('backups.png');

    // A backup now. The first order is taken back.
    await press(labelled('Back up now'));
    await p.until('that it waits', `${says('The server comes for it within a minute.')} && ${says('Asked for by Ada <img')}`);
    checks.oneOrderAtATime = await p.js(`!${labelled('Back up now')} && !${labelled('Choose a second place')}`);
    await press(labelled('Take it back'));
    await p.until('that it is taken back', says('Taken back.'));
    await press(labelled('Back up now'));
    await p.until('that it waits', says('within a minute.'));
    server.come('begins');
    await p.until('that it runs', `${says('A backup is being made')} && !${labelled('Take it back')}`);
    server.come();
    await p.until('that it is made', `${says('The backup is made.')} && ${says('1.5 GB, encrypted')}`);

    // A second place, with a mistake at first.
    await press(labelled('Choose a second place'));
    await type(field('What it is', 'select'), 'rest');
    await type(field('Address'), 'rest:https://SERVER/nettrades');
    await type(field('User name'), 'me');
    await type(field('Password for it'), 'wrong');
    await press(labelled('Test and use it'));
    await p.until('whose place it is', says('Not done: in 100% Sovereign AI backups stay on your own computers <img'));
    await press(`${box}.querySelector('.backups-tick input')`);
    await picture('backups-form.png');
    await press(labelled('Test and use it'));
    await p.until('that it waits', says('A place is being tested, and used if it works'));
    server.come('refused');
    await p.until('why it does not work', says('The place refused the sign-in.'));
    checks.whatWasTypedStays = await p.js(`${harmless} && ${field('Address')}.value === 'rest:https://SERVER/nettrades' && ${field('Password for it')}.type === 'password'`);
    await type(field('Password for it'), 'right');
    await press(labelled('Test and use it'));
    await p.until('that it waits', says('used if it works'));
    checks.sendsWhatWasTyped = last() === JSON.stringify(['POST', { what: 'use', place: 'rest:https://SERVER/nettrades', own: true, user: 'me', secret: 'right' }]);
    server.come();
    await p.until('that it is used', `${says('Every backup is sent to rest:https://SERVER/nettrades')} && ${says('make a new recovery kit')} && ${says('Nothing was sent there yet.')}`);
    await p.until('that the kit is out of date', `${says('so it is out of date.')} && ${says('./scripts/recovery-kit.sh create')}`);
    checks.formIsGone = await p.js(`!${box}.querySelector('form') && !${says('right')}`);
    await press(labelled('Test it'));
    await p.until('that it waits', says('A place is being tested.'));
    checks.testsAgain = last() === JSON.stringify(['POST', { what: 'test', place: 'rest:https://SERVER/nettrades', own: true }]);
    server.come();
    await p.until('that it works', says('works: a small file was written there, read and removed.'));
    await picture('backups-place.png');

    await press(labelled('Send no more'));
    await p.until('the question', says('Send no more backups there?'));
    checks.endingAsksFirst = !server.asked.some(([, body]) => body && body.what === 'forget');
    await press(labelled('Send no more'));
    await p.until('that it waits', says('Sending backups away ends'));
    server.come();
    await p.until('that it ended', says('No more backups are sent away.'));

    // Who may only look has no buttons.
    server.now.may_change = false;
    const q = await visit(`${site.base}/admin?tab=backup`);
    await q.until('the last backup', says('Last backup: '));
    checks.onlyLooking = await q.js(`${box}.querySelectorAll('button').length === 0`);

    checks.pagesFollowThePolicy = p.violations.length + q.violations.length === 0;
    finish(checks, { violations: [...p.violations, ...q.violations] });
});
