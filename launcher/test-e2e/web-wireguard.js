// =============================================================================
// FILE: launcher/test-e2e/web-wireguard.js
// PURPOSE:
//   The private network (#626, wireguard-admin.js) in a real window of the
//   console: a device is added and its key made in the window, a NODE is added
//   with a key of its own, one is removed. The server's visits come when the
//   test says so. The key that the window makes is checked with Node's crypto.
//
//   Run: npm run test:web-wireguard   (needs a display). test/screens.test.js
//   runs it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const server = require('./wireguard-stand-in')(EVIL);
const PASSED = '/admin/api/coordinator';

function answer({ method, pathname, url, body, json }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    if (![`${PASSED}/api/wireguard`, `${PASSED}/settings/wireguard.`].some((x) => pathname.startsWith(x))) return false;
    return json(...server.answer(method, (url || pathname).slice(PASSED.length), body));
}

/** The public half of a private key, both as WireGuard writes them. */
function publicOf(mine) {
    const der = Buffer.concat([Buffer.from('302e020100300506032b656e04220420', 'hex'), Buffer.from(mine, 'base64')]);
    const key = crypto.createPublicKey(crypto.createPrivateKey({ key: der, format: 'der', type: 'pkcs8' }));
    return key.export({ format: 'der', type: 'spki' }).subarray(-32).toString('base64');
}

app.whenReady().then(async () => {
    const site = await webApp({ '/admin': ['admin.html', { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=network`);
    const box = "document.querySelector('.wireguard-admin')";
    const labelled = (text) => `[...${box}.querySelectorAll('button')].find((b) => b.textContent.includes(${JSON.stringify(text)}))`;
    const press = (what) => p.js(`${what}.click(); 0;`);
    const says = (text) => `${box}?.textContent.includes(${JSON.stringify(text)})`;
    const input = (label) => `[...${box}.querySelectorAll('label')].find((l) => l.textContent.startsWith(${JSON.stringify(label)})).querySelector('input')`;
    const type = (what, text) => p.js(`{ const i = ${what}; i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input')); } 0;`);
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 900))');
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };

    await p.until('the devices', `${says('Laptop <img')} && ${says('Workshop')}`);
    checks.saysHowEachIs = await p.js(`${says('🟢 Connected')} && ${says('Never connected yet')} && ${says('One more device was added on the server itself')}`);
    await picture('wireguard.png');

    // A person's device: the key is made here.
    await press(labelled('Add a device'));
    await type(input('Name of the device'), 'Phone');
    await type(input('Who uses it'), 'mia');
    await p.until('who it can be for', labelled('mia@example.org'));
    await picture('wireguard-add.png');
    await press(labelled('Add it'));
    checks.needsAnOwner = server.asked.length === 0 && await p.js(says('Choose the person or the NODE'));
    await press(labelled('mia@example.org'));
    checks.offersTheAddress = await p.js(`${input('Address of the server')}.value === 'coordinator.example:51821'`);
    await press(labelled('Add it'));
    await p.until('the settings', `${box}.querySelector('pre')`);
    const text = await p.js(`${box}.querySelector('pre').textContent`);
    const [, mine] = /^PrivateKey = (.{44})$/m.exec(text) || [];
    const [method, where, sent] = server.asked.at(-1);
    checks.sendsOnlyThePublicHalf = method === 'POST' && where === '/api/wireguard/users' && !JSON.stringify(server.asked).includes(mine);
    checks.theHalvesBelongTogether = publicOf(mine) === sent.public_key;
    checks.forThatPerson = sent.principal_id.startsWith('prn_') && sent.name === 'Phone';
    checks.settingsAreWhole = text.includes('Address = 10.10.10.4/32') && text.includes('Endpoint = coordinator.example:51821') && text.includes('AllowedIPs = 10.10.10.0/24');
    checks.savesAFile = await p.js(`${box}.querySelector('a[download="nettrades.conf"]').href.startsWith('blob:')`);
    checks.saysThatItWaits = await p.js(says('The server adds it within a minute'));
    await picture('wireguard-settings.png');
    server.come();
    await p.until('that it is added', `!${says('The server adds it within a minute')}`);
    await press(labelled('I have them'));
    checks.theKeyIsGone = !(await p.js('document.documentElement.outerHTML')).includes(mine);

    // A NODE has a key already.
    await press(labelled('Add a device'));
    await type(input('Name of the device'), 'Office');
    await type(input('Who uses it'), 'office');
    await p.until('the NODE', labelled('office-pc'));
    await press(labelled('office-pc'));
    await press(`[...${box}.querySelectorAll('input[type=radio]')][1]`);
    const its = `${'N'.repeat(42)}A=`;
    await type(input('Its public key'), its);
    await press(labelled('Add it'));
    await p.until('the settings', `${box}.querySelector('pre')`);
    checks.aNodeKeepsItsKey = await p.js(`!${box}.querySelector('pre').textContent.includes('PrivateKey =') && ${box}.querySelector('pre').textContent.includes('PersistentKeepalive = 25')`)
        && server.asked.at(-1)[2].public_key === its && server.asked.at(-1)[2].node_key === 'nk-1';
    await press(labelled('I have them'));

    // A network of their own for computers: switched on, used, and off again.
    await press(labelled('Switch it on'));
    await p.until('that the server makes it', says('The server makes it within a minute'));
    checks.switchesASetting = JSON.stringify(server.asked.at(-1)) === JSON.stringify(['PUT', '/settings/wireguard.computers', { value: 1 }]);
    server.come();
    await p.until('that it is there', says('On, with no computer yet: 10.100.0.0/16'));
    await press(labelled('Add a device'));
    await type(input('Name of the device'), 'Worker');
    await type(input('Who uses it'), 'office');
    await p.until('the NODE', labelled('office-pc'));
    await press(labelled('office-pc'));
    const its2 = `[...${box}.querySelectorAll('label')].find((l) => l.textContent.startsWith('It is a NODE or a GPU worker')).querySelector('input')`;
    checks.aNodeGoesThere = await p.js(`${its2}.checked && ${input('Address of the server')}.value === 'coordinator.example:51820'`);
    await picture('wireguard-computers-add.png');
    await press(labelled('Add it'));
    await p.until('the settings', `${box}.querySelector('pre')`);
    checks.hasTheSettingsOfThatNetwork = await p.js(`${box}.querySelector('pre').textContent.includes('AllowedIPs = 10.100.0.0/16') && ${box}.querySelector('pre').textContent.includes('PublicKey = CCCC')`)
        && server.asked.at(-1)[2].network === 'computers';
    await press(labelled('I have them'));
    server.come();
    await p.until('the computer', says('On, with one computer'));
    await picture('wireguard-computers.png');
    await press(labelled('Switch it off'));
    checks.switchingOffAsksFirst = await p.js(says('One computer can\'t connect then')) && server.asked.at(-1)[0] === 'POST';
    await press(labelled('Switch it off'));
    await p.until('that it is off', says('Off. One computer has an address in it'));

    // Removing asks first, and says that it isn't done yet.
    server.come();
    const remove = `[...${box}.querySelectorAll('li')].find((l) => l.textContent.includes('Laptop')).querySelector('button')`;
    await press(remove);
    checks.removingAsksFirst = await p.js(`document.activeElement === ${labelled('Keep it')}`);
    await press(labelled('Remove it'));
    await p.until('that it goes', `${says('One removed device can connect until the server comes')} && ![...${box}.querySelectorAll('li')].some((l) => l.textContent.includes('Laptop'))`);
    checks.removesThatOne = server.asked.at(-1)[1].endsWith('2') && server.asked.at(-1)[0] === 'DELETE';
    server.come();
    await p.until('that it is gone', `!${says('can connect until')}`);
    checks.isText = await p.js("document.title !== 'owned' && !document.querySelector('.wireguard-admin img')");

    // The server says nothing. Who may only look has no buttons.
    Object.assign(server.now, { may_change: false, may_switch: false, silent: true });
    const q = await visit(`${site.base}/admin?tab=network`);
    await q.until('the devices', says('Workshop'));
    checks.saysThatTheServerIsSilent = await q.js(says('nettrades-wireguard-console.timer'));
    checks.onlyLooking = await q.js(`${box}.querySelectorAll('button').length === 0`);

    checks.pagesFollowThePolicy = p.violations.length + q.violations.length === 0;
    finish(checks, { violations: [...p.violations, ...q.violations] });
});
