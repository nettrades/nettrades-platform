// =============================================================================
// FILE: launcher/test-e2e/web-providers.js
// PURPOSE:
//   The organisation's own sign-in (#638) in a real window: the administrator
//   connects Microsoft Entra ID in the console (providers-admin.js), tries it,
//   turns it on and off, and removes it.
//
//   Run: npm run test:web-providers   (needs a display). test/screens.test.js
//   runs it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

// A stand-in for src/core/routes/providers.py.
const TENANT = '1b4e28ba-2fa1-41d2-883f-0016d3cca427';
let provider = null;
let mayChange = true;
const sent = [];

function answer({ method, pathname, body, json }) {
    const asked = pathname.replace('/admin/api/coordinator', '');
    if (!asked.startsWith('/identity/providers')) return false;
    if (method === 'GET') {
        return json({
            providers: provider ? [provider] : [], may_change: mayChange,
            kinds: ['entra', 'google', 'oidc'].map((kind) => ({ kind, redirect_uri: `https://id.example.org/realms/nettrades/broker/own-${kind}/endpoint`, test_address: `https://ai.example.org/auth/login?with=${kind}` })),
        });
    }
    const data = body ? JSON.parse(body) : null;
    sent.push([`${method} ${asked}`, data]);
    if (method === 'DELETE') { provider = null; return json(null); }
    if (asked.endsWith('/state')) {
        if (data.state === 'on' && !provider.used) return json({ detail: `nobody has signed in with it yet ${EVIL}` }, 409);
        provider = { ...provider, state: data.state };
        return json(provider);
    }
    if (data.organisation !== TENANT) return json({ detail: `the tenant is the Directory (tenant) ID ${EVIL}` }, 422);
    provider = { kind: 'entra', state: 'test', used: false, ...provider, name: data.name || 'Microsoft', organisation: data.organisation, client_id: data.client_id };
    return json(provider);
}

app.whenReady().then(async () => {
    const site = await webApp({ '/admin': ['admin.html', { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=people`);
    const box = "[...document.querySelectorAll('.connections-admin')].find((b) => b.textContent.startsWith('Your organisation’s own sign-in'))";
    const labelled = (text) => `[...${box}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(text)})`;
    const field = (label) => `[...${box}.querySelectorAll('.connections-field')].find((f) => f.textContent.startsWith(${JSON.stringify(label)})).querySelector('input')`;
    const press = (what) => p.js(`${what}.click(); 0;`);
    const type = (what, text) => p.js(`${what}.value = ${JSON.stringify(text)}; 0;`);
    const says = (text) => `${box}?.textContent.includes(${JSON.stringify(text)})`;
    const harmless = "document.title !== 'owned' && !document.querySelector('.connections-admin img')";
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js(`${box}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };

    await p.until('that there is none', says('Not connected.'));
    await press(labelled('Connect your sign-in'));
    checks.threeKinds = await p.js(`['Microsoft Entra ID', 'Google Workspace', 'Another one (OpenID Connect)'].every((t) => ${box}.textContent.includes(t))`);
    await press(labelled('Microsoft Entra ID'));
    checks.givesTheAddressFirst = await p.js(says('https://id.example.org/realms/nettrades/broker/own-entra/endpoint'));
    await type(field('Directory (tenant) ID'), 'common');
    await type(field('Application (client) ID'), 'abc');
    await type(field('Client secret'), 'top-secret');
    await picture('providers-form.png');
    await press(labelled('Check and save'));
    await p.until('why not', says('Not saved: the tenant is the Directory (tenant) ID <img'));
    checks.whatWasTypedStays = await p.js(`${harmless} && ${field('Client secret')}.type === 'password' && ${field('Client secret')}.value === 'top-secret'`);
    await type(field('Directory (tenant) ID'), TENANT);
    await press(labelled('Check and save'));
    await p.until('how to try it', `${says('Being tried')} && ${says('https://ai.example.org/auth/login?with=entra')}`);
    checks.enters = JSON.stringify(sent.at(-1)) === JSON.stringify(['PUT /identity/providers/entra', { name: '', organisation: TENANT, client_id: 'abc', client_secret: 'top-secret' }]);
    checks.showsNoSecret = await p.js(`!document.body.innerHTML.includes('top-secret')`);
    await picture('providers-try.png');

    await press(labelled('Turn it on'));
    await p.until('why not yet', says('Not changed: nobody has signed in with it yet <img'));
    checks.harmless = await p.js(harmless);
    provider.used = true;
    await press(labelled('Turn it on'));
    await p.until('that it is on', says('It is on the sign-in page now.'));
    checks.removingOnlyWhenOff = await p.js(`!${labelled('Remove')}`);
    await picture('providers-on.png');

    // A new secret. Who the organisation is stays, because people have used it.
    await press(labelled('Change'));
    checks.whoItIsStays = await p.js(`${field('Directory (tenant) ID')}.readOnly && !${field('Application (client) ID')}.readOnly && !${field('Client secret')}.required`);
    await type(field('Name on the button'), 'Work account');
    await press(labelled('Save'));
    await p.until('the new name', says('Work account'));
    checks.keepsTheSecret = !('client_secret' in sent.at(-1)[1]);

    await press(labelled('Turn it off'));
    await p.until('that it is off', says('Nobody can sign in with it.'));
    await press(labelled('Remove'));
    checks.removingAsksFirst = await p.js(says('need a password here from then on')) && !sent.some(([what]) => what.startsWith('DELETE'));
    await press(labelled('Remove it'));
    await p.until('that it is gone', says('It is removed, and its secret is forgotten.'));

    mayChange = false;
    const q = await visit(`${site.base}/admin?tab=people`);
    await q.until('what an auditor sees', says('Not connected.'));
    checks.anAuditorOnlyReads = await q.js(`!${box}.querySelector('button')`);
    checks.pagesFollowThePolicy = p.violations.length === 0 && q.violations.length === 0;
    finish(checks, { violations: [...p.violations, ...q.violations] });
});
