// =============================================================================
// FILE: launcher/test-e2e/web-mail.js
// PURPOSE:
//   Notifications by e-mail (#624) in a real window: the administrator sets up
//   the mail server in the console (mail-admin.js), and everybody chooses under
//   the bell what they get (static/bell.js).
//
//   Run: npm run test:web-mail   (needs a display). test/screens.test.js runs
//   it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

// A stand-in for src/core/routes/mail.py and routes/notifications.py.
let server = null;
// As src/core/connection_steps.py answers.
const problem = { step: 'port', wrong: `The connection is refused on this port. ${EVIL}`, todo: 'Check the port.', steps: [['Name', 'works'], ['Port', 'failed'], ['Sign-in', 'not_known']].map(([title, result]) => ({ title, result })) };
let testError = `the mail server doesn't take mails for ada@example.org ${EVIL}`;
let kinds = ['key_ending'];
let signIn = { state: 'off', why: '' }; // src/core/keycloak_mail.py
const sent = [];
const choice = () => ({
    on: Boolean(server && server.enabled), address: 'ada@example.org',
    kinds: [['key_ending', 'An API key ends soon'], ['node_offline', `A computer is offline ${EVIL}`]].map(([kind, about]) => ({ kind, about, wanted: kinds.includes(kind) })),
});

function answer({ method, pathname, body, json }) {
    const data = body ? JSON.parse(body) : null;
    if (pathname.startsWith('/ui/notifications')) {
        if (!pathname.endsWith('/mail')) return json({ notifications: [], unread: 0, again_in: 60 });
        if (method === 'PUT') { sent.push(['choose', data]); kinds = data.kinds; }
        return json(choice());
    }
    const asked = pathname.replace('/admin/api/coordinator', '');
    if (asked === '/connections') return json({ connections: [], kinds: ['odoo'], capabilities: {}, workspace_names: {}, may_change: true });
    if (!asked.startsWith('/mail')) return false;
    if (method === 'GET') return json({ server, may_change: true, sign_in: signIn });
    sent.push([`${method} ${asked}`, data]);
    if (asked === '/mail/test') { if (testError) Object.assign(server, { status: 'failed', last_test_error: testError, problem }); else server.status = 'ok'; return json({ to: 'ada@example.org', error: testError }); }
    if (method === 'DELETE') { server = null; return json(null); }
    if (asked === '/mail/sender') { Object.assign(server, data); return json(server); }
    if (data.password === 'wrong') return json({ detail: `the mail server refuses the user name or the password ${EVIL}` }, 422);
    server = { username: '', status: 'ok', last_test_error: '', ...data };
    delete server.password;
    return json(server);
}

const user = { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' };

app.whenReady().then(async () => {
    const site = await webApp({ '/admin': ['admin.html', user], '/chat': ['index.html', user] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=connections`);
    const box = "[...document.querySelectorAll('.connections-admin')].find((b) => b.textContent.startsWith('Notifications by e-mail'))";
    const labelled = (text) => `[...${box}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(text)})`;
    const field = (label, tag = 'input') => `[...${box}.querySelectorAll('.connections-field')].find((f) => f.textContent.startsWith('${label}')).querySelector('${tag}')`;
    const press = (what) => p.js(`${what}.click(); 0;`);
    const type = (what, text) => p.js(`${what}.value = ${JSON.stringify(text)}; ${what}.dispatchEvent(new Event('change')); 0;`);
    const says = (text) => `${box}?.textContent.includes(${JSON.stringify(text)})`;
    const harmless = "document.title !== 'owned' && !document.querySelector('.connections-admin img, .bell img')";
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 900))');
        await p.win.webContents.capturePage(); // the first one can be the page from before
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };
    const bell = "document.querySelector('.bell-button')";
    const list = "document.querySelector('.bell-list')";

    await p.until('that there is none', says('No mail server is set up, so nothing is sent.'));
    await press(bell);
    await p.until('the list', `${list}.textContent.includes('Nothing yet')`);
    checks.theBellSaysNothingWithoutAServer = await p.js(`!${list}.textContent.includes('By e-mail')`);
    await press(bell);

    await press(labelled('Set up the mail server'));
    await type(field('Mail server'), 'mail.example.org');
    await type(field('User name'), 'nettrades');
    await type(field('Password'), 'wrong');
    await type(field('Mails come from'), 'ai@example.org');
    await picture('mail-form.png');
    await press(labelled('Try it and switch on'));
    await p.until('why not', says('Not saved: the mail server refuses the user name or the password <img'));
    checks.whatWasTypedStays = await p.js(`${harmless} && ${field('Mail server')}.value === 'mail.example.org' && ${field('Password')}.type === 'password'`);
    await type(field('Password'), 'right');
    await press(labelled('Try it and switch on'));
    await p.until('that it works', says('Now send yourself a test message.'));
    checks.enters = JSON.stringify(sent.at(-1)) === JSON.stringify(['PUT /mail/server', { host: 'mail.example.org', port: 587, security: 'starttls', place: 'own', enabled: true, sender: 'ai@example.org', sender_name: 'NETTRADES', username: 'nettrades', password: 'right' }]);
    checks.showsNoPassword = await p.js(`!${says('right')} && ${says('signs in as nettrades')}`);

    await press(labelled('Send me a test message'));
    await p.until('why it did not go', `${says('Not sent: the mail server doesn\'t take mails')} && ${says('Doesn\'t work:')}`);
    const walk = `[...${box}.querySelectorAll('.connections-problem li')].map((l) => l.textContent).join()`;
    checks.saysHowFarItCame = await p.js(`${harmless} && ${walk} === '✓ Name: works,✗ Port: fails,– Sign-in: not known yet' && ${says('Check the port.')}`);
    await picture('mail-problem.png');
    testError = '';
    await press(labelled('Send me a test message'));
    await p.until('that it went', says('The mail server has taken a message to ada@example.org.'));
    checks.nothingToDoWhenItWorks = await p.js(`!${box}.querySelector('.connections-problem')`);
    await picture('mail-admin.png');

    // The sign-in page uses it too, and the line says so, or why it doesn't.
    checks.saysThatTheSignInPageHasNothing = await p.js(says('There is no “Forgot password?” on the sign-in page.'));
    signIn = { state: 'failed', why: `The sign-in service didn't take the settings. ${EVIL}` };
    await press(labelled('Send me a test message'));
    await p.until('why the sign-in page has none', says('couldn\'t be changed. The sign-in service didn\'t take the settings. <img'));
    checks.theReasonIsOnlyText = await p.js(harmless);
    signIn = { state: 'on', why: '' };
    await press(labelled('Send me a test message'));
    await p.until('that people get a link', says('People who forgot their password get a link by e-mail'));

    // Another server needs the password again; the port says how it is encrypted.
    await press(labelled('Another server or password'));
    checks.nothingToReadAgain = await p.js(`${field('Mail server')}.value === 'mail.example.org' && ${field('Password')}.value === ''`);
    await type(field('Port', 'select'), '465');
    await type(field('Password'), 'right');
    await press(labelled('Use this server'));
    await p.until('the other port', says('Port 465'));
    checks.encryptedFromTheStart = sent.at(-1)[1].security === 'tls';
    await press(labelled('Change the sender'));
    await type(field('With the name'), 'Our AI');
    await press(labelled('Save'));
    await p.until('the new name', says('Our AI <ai@example.org>'));

    // What a person gets.
    await press(bell);
    await p.until('the way to choose', `${list}.textContent.includes('By e-mail…')`);
    await press(`${list}.querySelector('.bell-all')`);
    await p.until('the kinds', `${list}.querySelectorAll('.bell-mail input').length === 2`);
    checks.showsWhatIsWanted = await p.js(`${harmless} && !${list}.hidden && [...${list}.querySelectorAll('.bell-mail input')].map((i) => i.checked).join() === 'true,false' && ${list}.textContent.includes('ada@example.org')`);
    await picture('mail-choice.png');
    await p.js(`${list}.querySelectorAll('.bell-mail input').forEach((i) => i.click()); ${list}.querySelector('.bell-mail button').click(); 0;`);
    await p.until('that it is saved', `${list}.textContent.includes('Saved.')`);
    checks.chooses = JSON.stringify(sent.at(-1)) === JSON.stringify(['choose', { kinds: ['node_offline'] }]);
    await press(`${list}.querySelector('header button')`);
    await p.until('the list again', `${list}.textContent.includes('Nothing yet')`);
    await press(bell);

    await press(labelled('Switch off'));
    await p.until('that it is off', says('Switched off'));
    checks.noTestWhenOff = await p.js(`!${labelled('Send me a test message')}`);
    await press(labelled('Remove'));
    await p.until('the question', says('Remove the mail server?'));
    checks.removingAsksFirst = !sent.some(([what]) => what.startsWith('DELETE'));
    await press(labelled('Remove it'));
    await p.until('that it is gone', says('its password is forgotten'));

    checks.pagesFollowThePolicy = p.violations.length === 0;
    finish(checks, { violations: p.violations });
});
