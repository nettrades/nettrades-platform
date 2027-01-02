// =============================================================================
// FILE: launcher/mail-admin.js
// PURPOSE:
//   The organisation's mail server, through which notifications also come by
//   e-mail (#624, src/core/routes/mail.py): enter it, send a test message,
//   switch it off, remove it. The sign-in page uses it too, for "Forgot
//   password?" (src/core/keycloak_mail.py), and a line says how that is. For the Launcher's Organisation and the
//   Coordinator's admin console, below the business systems:
//     MailAdmin.panel({ call })
//   It looks as they do (connections-admin.css). The image of the web pages
//   holds a copy of this file and dom.js.
//
//   The password goes to the Coordinator once, when it is typed in. No answer
//   ever holds it. So another server needs it again; another sender doesn't.
//
//   Which kinds of notifications a person gets is not here: everybody chooses
//   that under the bell.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const PLACES = [['own', 'On our own computers'], ['cloud', 'At a provider, over the internet']];
    // What mail servers use, the usual one first.
    const PORTS = [['587', '587, the usual one'], ['465', '465, encrypted from the start'], ['25', '25, inside the organisation'], ['2525', '2525']];

    /** Port 465 speaks TLS from the first byte; the others change to it. */
    const securityOf = (port) => (Number(port) === 465 ? 'tls' : 'starttls');

    /** Why it was not done, for a person. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
    }

    /** How the server is: [text, whether somebody has to look at it]. */
    function state(server) {
        if (!server.enabled) return ['Switched off', false];
        return server.status === 'failed' ? [`Doesn't work: ${server.last_test_error}`, true] : ['On', false];
    }

    /** What the sign-in page does with this mail server (keycloak_mail.py), as
     *  [text, whether somebody has to look at it]. null: nothing to say. */
    function signIn(about, hasServer) {
        const { state: how, why } = about || { state: 'off' };
        if (how === 'on') return ['People who forgot their password get a link by e-mail, from “Forgot password?” on the sign-in page.', false];
        if (how === 'waiting') return ['The sign-in page is being changed. This takes a minute or two.', false];
        if (how === 'failed') return [`“Forgot password?” on the sign-in page couldn't be changed. ${why} It is tried again every ten minutes.`, true];
        if (how === 'away') return ['The program on the server that looks after “Forgot password?” doesn\'t answer. Look there with: systemctl status nettrades-keycloak-mail-console.timer', true];
        return hasServer ? ['There is no “Forgot password?” on the sign-in page.', false] : null;
    }

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);
    const field = (label, input, hint) => h('label', { class: 'connections-field' }, h('span', {}, label), input, hint && h('small', {}, hint));
    const input = (more) => h('input', { type: 'text', autocomplete: 'off', spellcheck: false, ...more });

    function panel({ call }) {
        let has = { server: null, may_change: false };
        const place = h('div', {});
        const page = h('p', { class: 'mail-sign-in' }); // about the sign-in page
        const status = h('p', { class: 'connections-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };

        /** A form with its buttons. send() says what is wrong, or ''. */
        function form(fields, action, send) {
            const said = h('p', { class: 'connections-status failed', role: 'status' });
            const go = h('button', { type: 'submit', class: 'btn btn-primary' }, action);
            const el = h('form', {
                class: 'connections-form',
                submit: async (e) => {
                    e.preventDefault();
                    go.disabled = true;
                    said.textContent = '';
                    const wrong = await send();
                    go.disabled = false;
                    if (wrong) said.textContent = `Not saved: ${wrong}`;
                },
            }, fields, h('div', { class: 'connections-buttons' }, go, button('Cancel', back)), said);
            place.replaceChildren(el);
            el.querySelector('input').focus();
        }

        const senderFields = (s) => {
            const sender = input({ type: 'email', required: true, maxlength: 254, placeholder: 'nettrades@example.org', value: s ? s.sender : '' });
            const name = input({ maxlength: 100, value: s ? s.sender_name : 'NETTRADES' });
            return { fields: [field('Mails come from', sender, 'An address that your mail server may send from.'), field('With the name', name)], read: () => ({ sender: sender.value.trim(), sender_name: name.value.trim() }) };
        };

        function enter() {
            const s = has.server;
            const host = input({ required: true, maxlength: 253, placeholder: 'mail.example.org', value: s ? s.host : '' });
            const port = h('select', {}, PORTS.map(([value, name]) => h('option', { value, selected: s !== null && String(s.port) === value }, name)));
            const user = input({ maxlength: 320, value: s ? s.username : '' });
            const password = input({ type: 'password', autocomplete: 'new-password', maxlength: 4096 });
            const where = h('select', {}, PLACES.map(([value, name]) => h('option', { value, selected: s !== null && s.place === value }, name)));
            const ca = h('textarea', { rows: 3, maxlength: 20000, spellcheck: false, placeholder: '-----BEGIN CERTIFICATE-----' });
            const from = senderFields(s);
            say('');
            form([
                field('Mail server', host),
                field('Port', port),
                field('User name', user),
                field('Password', password, s ? 'It can\'t be shown, so type it in again.' : 'Leave both empty if your server knows this computer without them.'),
                field('Where it runs', where, 'In the mode 100% Sovereign AI only a server on your own computers is used.'),
                from.fields,
                h('details', {}, h('summary', {}, 'More, when the server needs it'),
                    field('Certificate', ca, 'When its certificate comes from your organisation, the certificate of that authority (PEM). The sign-in page starts again for it once, so nobody can sign in for about a minute.')),
            ], s ? 'Use this server' : 'Try it and switch on', async () => {
                const body = { host: host.value.trim(), port: Number(port.value), security: securityOf(port.value), place: where.value, enabled: true, ...from.read() };
                for (const [name, value] of [['username', user.value.trim()], ['password', password.value], ['ca', ca.value.trim()]]) if (value) body[name] = value;
                say('Trying it…');
                const r = await call('PUT', '/mail/server', body);
                if (!r.ok) { say(''); return failure(r); }
                await box.refresh();
                say('The mail server takes the sign-in. Now send yourself a test message.');
                return '';
            });
        }

        function sender() {
            const from = senderFields(has.server);
            say('');
            form(from.fields, 'Save', () => save({ ...from.read(), enabled: has.server.enabled }));
        }

        async function save(body) {
            const r = await call('PUT', '/mail/sender', body);
            if (!r.ok) return failure(r);
            await box.refresh();
            say('Saved.');
            return '';
        }

        async function turn(enabled) {
            const wrong = await save({ sender: has.server.sender, sender_name: has.server.sender_name, enabled });
            if (wrong) say(`Not saved: ${wrong}`, true);
        }

        async function test() {
            say('Sending…');
            const r = await call('POST', '/mail/test');
            await box.refresh();
            if (!r.ok) say(`Not sent: ${failure(r)}`, true);
            else if (r.data.error) say(`Not sent: ${r.data.error}`, true);
            else say(`The mail server has taken a message to ${r.data.to}. Look whether it has come.`);
        }

        function remove() {
            say('');
            place.replaceChildren(h('form', {
                class: 'connections-form', submit: async (e) => {
                    e.preventDefault();
                    const r = await call('DELETE', '/mail/server');
                    if (r.ok) await box.refresh();
                    say(r.ok ? 'The mail server is removed, and its password is forgotten.' : `Not removed: ${failure(r)}`, !r.ok);
                },
            }, h('p', {}, h('strong', {}, 'Remove the mail server?'), ' Nobody gets notifications by e-mail any more. On the pages they stay. The sign-in page has no “Forgot password?” any more.'),
            h('div', { class: 'connections-buttons' }, button('Go back', back), h('button', { type: 'submit', class: 'btn btn-danger' }, 'Remove it'))));
            place.querySelector('button').focus();
        }

        function show() {
            const s = has.server;
            const line = signIn(has.sign_in, s !== null);
            page.replaceChildren(line ? h('small', { class: line[1] ? 'connections-look' : '' }, line[0]) : '');
            if (!s) {
                place.replaceChildren(h('div', { class: 'connections-row' }, h('span', {}, 'No mail server is set up, so nothing is sent.'), has.may_change && button('Set up the mail server', enter, 'primary')));
                return;
            }
            const [text, look] = state(s);
            place.replaceChildren(h('div', { class: 'connections-row' },
                h('span', {}, h('strong', {}, s.host), ' ', h('span', { class: look ? 'connections-look' : '' }, text),
                    h('small', {}, `Port ${s.port}, encrypted${s.place === 'own' ? '' : ' · at a provider'}${s.username && ` · signs in as ${s.username}`}`),
                    h('small', {}, `Mails come from ${s.sender_name} <${s.sender}>`)),
                has.may_change && h('span', { class: 'connections-buttons' },
                    s.enabled && button('Send me a test message', test),
                    button(s.enabled ? 'Switch off' : 'Switch on', () => turn(!s.enabled)),
                    button('Change the sender', sender), button('Another server or password', enter), button('Remove', remove))), (s.enabled && s.status === 'failed' && root.ConnectionsAdmin.problem(s.problem)) || '');
        }

        function back() {
            say('');
            show();
            const first = place.querySelector('button');
            if (first) first.focus();
        }

        const box = h('section', { class: 'connections-admin card' },
            h('h3', {}, 'Notifications by e-mail'),
            h('p', { class: 'connections-hint' }, 'People hear of what matters when they aren\'t signed in. It goes through your own mail server. A mail holds a title and a link, nothing of a document or a conversation. Everybody chooses under the bell what they get.'),
            place, page, status);
        box.refresh = async () => {
            say('');
            const r = await call('GET', '/mail');
            if (!r.ok) {
                place.replaceChildren(h('p', { class: 'failed' }, failure(r)));
                return;
            }
            has = r.data;
            show();
        };
        return box;
    }

    const api = { panel, securityOf, signIn, state };
    root.MailAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
