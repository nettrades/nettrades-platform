// =============================================================================
// FILE: launcher/providers-admin.js
// PURPOSE:
//   The organisation's own sign-in (#638, src/core/routes/providers.py): people
//   use the account that they have at work, at Microsoft, Google or another
//   provider with OpenID Connect. For the Launcher's Organisation and the
//   Coordinator's admin console, below the people:
//     ProvidersAdmin.panel({ call })
//   It looks as the connections do (connections-admin.css). The image of the web
//   pages holds a copy of this file and dom.js.
//
//   The way is the same for each: copy an address to the provider, enter what it
//   gives, try it, turn it on. The Coordinator refuses to turn it on before
//   somebody has signed in with it, and says why.
//
//   The secret goes to the Coordinator once, when it is typed in. No answer
//   ever holds it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    // kind: [name, what names the organisation there, an example, what the
    // program's ID is called there, what to do at the provider]
    const KINDS = {
        entra: ['Microsoft Entra ID', 'Directory (tenant) ID', '1b4e28ba-2fa1-41d2-883f-0016d3cca427', 'Application (client) ID',
            'In the Microsoft Entra admin center, register an application for the accounts of your organisation only. Its platform is Web, with this redirect URI:'],
        google: ['Google Workspace', 'Domain of your addresses', 'example.org', 'Client ID',
            'In the Google Cloud console, under Google Auth Platform, make a client of the type Web application. Its audience is Internal. The authorised redirect URI is:'],
        oidc: ['Another one (OpenID Connect)', 'Issuer, with https:// before it', 'https://…', 'Client ID',
            'At your provider, make a client for a web application with a secret (OpenID Connect, authorisation code). Its redirect URI is:'],
    };
    const STATES = { off: 'Off', test: 'Being tried: not on the sign-in page yet', on: 'On' };

    /** Why it was not done, for a person. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
    }

    /** What to do next, in a sentence; '' when nothing is left to do. */
    function next(provider) {
        if (provider.state === 'off') return 'Nobody can sign in with it.';
        if (provider.state === 'on') return '';
        return provider.used ? 'Somebody has signed in with it. You can turn it on.'
            : 'Try it: open this address in a private window and sign in with your account at work. It then says that you have no access yet, unless you have used a personal link. That is right.';
    }

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);
    const field = (label, input, hint) => h('label', { class: 'connections-field' }, h('span', {}, label), input, hint && h('small', {}, hint));
    const input = (more) => h('input', { type: 'text', autocomplete: 'off', spellcheck: false, required: true, ...more });

    function panel({ call }) {
        let has = { providers: [], kinds: [], may_change: false };
        const place = h('div', {});
        const status = h('p', { class: 'connections-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const about = (kind) => has.kinds.find((k) => k.kind === kind) || {};

        /** An address to take elsewhere. */
        function address(text) {
            const copied = h('span', { role: 'status' });
            return h('div', { class: 'connections-field' }, h('code', { tabindex: 0 }, text), h('div', { class: 'connections-buttons' },
                button('Copy', async () => {
                    try { await navigator.clipboard.writeText(text); copied.textContent = 'Copied.'; } catch { copied.textContent = 'Not copied. Select the text instead.'; }
                }), copied));
        }

        function choose() {
            say('');
            const free = Object.keys(KINDS).filter((k) => !has.providers.some((p) => p.kind === k));
            place.replaceChildren(h('p', {}, 'Where do your people have their accounts?'),
                h('div', { class: 'connections-buttons' }, free.map((k) => button(KINDS[k][0], () => enter(k))), button('Cancel', back)));
            place.querySelector('button').focus();
        }

        function enter(kind, now = null) {
            const [title, where, example, id, todo] = KINDS[kind];
            const fixed = Boolean(now && now.used);
            const org = input({ maxlength: 500, placeholder: example, value: now ? now.organisation : '', readOnly: fixed });
            // Where people keep their ID with another program (providers.py).
            const anew = fixed && kind !== 'oidc';
            const client = input({ maxlength: 255, value: now ? now.client_id : '', readOnly: fixed && !anew });
            const secret = input({ type: 'password', autocomplete: 'new-password', maxlength: 1000, required: !now });
            const name = input({ maxlength: 60, value: now ? now.name : '', required: false, placeholder: kind === 'oidc' ? 'Your organisation' : title.split(' ')[0] });
            const said = h('p', { class: 'connections-status failed', role: 'status' });
            const go = h('button', { type: 'submit', class: 'btn btn-primary' }, now ? 'Save' : 'Check and save');
            say('');
            place.replaceChildren(h('form', {
                class: 'connections-form',
                submit: async (e) => {
                    e.preventDefault();
                    go.disabled = true;
                    said.textContent = '';
                    const body = { name: name.value.trim(), organisation: org.value.trim(), client_id: client.value.trim() };
                    if (secret.value) body.client_secret = secret.value;
                    const r = await call('PUT', `/identity/providers/${kind}`, body);
                    go.disabled = false;
                    if (!r.ok) { said.textContent = `Not saved: ${failure(r)}`; return; }
                    await box.refresh();
                    say(now ? 'Saved.' : 'Saved. Nobody sees it on the sign-in page until you turn it on.');
                },
            }, h('h4', {}, title), h('p', {}, todo), address(about(kind).redirect_uri),
            h('p', {}, 'Then enter what you find there:'),
            field(where, org, fixed ? `People have signed in with it, so this ${anew ? 'stays' : 'and the next field stay'}. To connect another one, remove this one first.` : null),
            field(id, client),
            field('Client secret', secret, now ? 'Leave it empty to keep the one that is there.' : 'The value, not the ID of the secret. It can’t be shown here again.'),
            field('Name on the button', name),
            h('div', { class: 'connections-buttons' }, go, button('Cancel', back)), said));
            place.querySelector('input:not([readonly])').focus();
        }

        async function turn(kind, state) {
            say('');
            const r = await call('PUT', `/identity/providers/${kind}/state`, { state });
            if (r.ok) await box.refresh();
            say(r.ok ? { on: 'It is on the sign-in page now.', off: 'It is off. Whoever is signed in stays so until their session ends.', test: 'You can try it now.' }[state] : `Not changed: ${failure(r)}`, !r.ok);
        }

        function remove(p) {
            say('');
            place.replaceChildren(h('form', {
                class: 'connections-form', submit: async (e) => {
                    e.preventDefault();
                    const r = await call('DELETE', `/identity/providers/${p.kind}`);
                    if (r.ok) await box.refresh();
                    say(r.ok ? 'It is removed, and its secret is forgotten.' : `Not removed: ${failure(r)}`, !r.ok);
                },
            }, h('p', {}, h('strong', {}, `Remove the sign-in with ${p.name}?`), ' People who use it need a password here from then on: “New password” in the list of people gives them one. To pause it, leave it off.'),
            h('div', { class: 'connections-buttons' }, button('Go back', back), h('button', { type: 'submit', class: 'btn btn-danger' }, 'Remove it'))));
            place.querySelector('button').focus();
        }

        function row(p) {
            const hint = next(p);
            const trying = p.state === 'test' && !p.used && about(p.kind).test_address;
            return h('li', {}, h('div', { class: 'connections-row' },
                h('span', {}, h('strong', {}, p.name), ' ', h('span', { class: p.state === 'test' ? 'connections-look' : '' }, STATES[p.state]),
                    h('small', {}, `${KINDS[p.kind][0]} · ${p.organisation}`), hint && h('small', {}, hint)),
                has.may_change && h('span', { class: 'connections-buttons' },
                    p.state === 'test' && button('Turn it on', () => turn(p.kind, 'on'), 'primary'),
                    p.state === 'off' && button(p.used ? 'Turn it on' : 'Try it', () => turn(p.kind, p.used ? 'on' : 'test'), 'primary'),
                    p.state !== 'off' && button('Turn it off', () => turn(p.kind, 'off')),
                    button('Change', () => enter(p.kind, p)),
                    p.state === 'off' && button('Remove', () => remove(p)))),
            trying && address(trying));
        }

        function show() {
            const all = has.providers;
            place.replaceChildren(
                all.length ? h('ul', { class: 'connections-list' }, all.map(row)) : h('p', {}, 'Not connected. People sign in with an e-mail address and a password that they have here.'),
                has.may_change && all.length < Object.keys(KINDS).length ? button(all.length ? 'Connect another one' : 'Connect your sign-in', choose, all.length ? 'secondary' : 'primary') : '');
        }

        function back() {
            say('');
            show();
            const first = place.querySelector('button');
            if (first) first.focus();
        }

        const box = h('section', { class: 'connections-admin card' },
            h('h3', {}, 'Your organisation’s own sign-in'),
            h('p', { class: 'connections-hint' }, 'People use the account that they have at work, with the rules that it has there, such as a second factor. It lets nobody in by itself: you still invite each person, with a personal link. The provider learns who signs in and when, and nothing of what they do here.'),
            place, status);
        box.refresh = async () => {
            say('');
            const r = await call('GET', '/identity/providers');
            if (!r.ok) {
                place.replaceChildren(h('p', { class: 'failed' }, failure(r)));
                return;
            }
            has = r.data;
            show();
        };
        return box;
    }

    const api = { panel, next };
    root.ProvidersAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
