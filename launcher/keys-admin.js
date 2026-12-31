// =============================================================================
// FILE: launcher/keys-admin.js
// PURPOSE:
//   API keys (#272, src/core/routes/application_keys.py), with which programs
//   use the organisation's AI. Two panels:
//     KeysAdmin.mine({ call })   somebody's own keys: the web page /keys, and
//                                "Connect apps" in the Launcher
//     KeysAdmin.panel({ call })  every key, and the accounts for machines
//                                (src/core/routes/service_accounts.py): the
//                                Launcher's Settings and the Coordinator's
//                                admin console
//   The image of the web pages holds a copy of this file, keys-admin.css and
//   dom.js.
//
//   A key is in one answer of the Coordinator only. The panel shows it until it
//   is hidden, and keeps it nowhere.
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. The Coordinator decides what is allowed; its answer
//   also says what the caller may do, so that no button is there in vain.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    // What a key is for, in words, and the scopes that it needs. only: the scope
    // that no other use has.
    const USES = [
        { scopes: ['inference', 'models:read'], name: 'Use the AI models', about: 'For programs that work with the API of OpenAI or Anthropic: editors, scripts and other tools.' },
        { scopes: ['agents'], name: 'Run agents', about: 'For programs that start the agents of this Coordinator.' },
        { scopes: ['mcp', 'inference', 'models:read', 'documents:read'], only: 'mcp', name: 'Connect an AI program (MCP)', about: 'For AI programs that speak the Model Context Protocol. They can ask the models and search the documents of the workspace. Their address ends in /api/mcp. An administrator turns this on under Settings.' },
    ];
    const DAY = 24 * 3600 * 1000;
    const SOON = 14; // days before the end from which it stands out

    /** Why it was not done, for a person. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
    }

    /** How long a key can last: [days, text], within the administrator's limit. 0 is without an end. */
    function lengths(max) {
        const some = [[7, '7 days'], [30, '30 days'], [90, '90 days'], [365, 'A year']].filter(([d]) => !max || d <= max);
        if (max && !some.some(([d]) => d === max)) some.push([max, `${max} days, the longest here`]);
        return max ? some : [...some, [0, 'Until it is revoked']];
    }

    /** What a key may do, in words. */
    function uses(scopes) {
        const said = USES.filter((u) => (u.only ? scopes.includes(u.only) : u.scopes.some((s) => scopes.includes(s)))).map((u) => u.name);
        return said.length ? said.join(', ') : scopes.join(', ');
    }

    /** What to know about a key, in a line. soon: it ends in the next days. */
    function facts(key, now = Date.now()) {
        const day = (time) => new Date(time).toLocaleDateString();
        const left = key.expires_at ? Math.ceil((new Date(key.expires_at) - now) / DAY) : null;
        const end = key.revoked ? `revoked on ${day(key.revoked_at)}${key.revoked_by_name ? ` by ${key.revoked_by_name}` : ''}${key.revoked_reason ? `: ${key.revoked_reason}` : ''}`
            : left === null ? 'no end' : left <= 0 ? `ended on ${day(key.expires_at)}`
                : left <= SOON ? `ends in ${left === 1 ? '1 day' : `${left} days`}` : `until ${day(key.expires_at)}`;
        const limits = [key.quota_per_minute && `${key.quota_per_minute.toLocaleString()} a minute`, key.quota_per_day && `${key.quota_per_day.toLocaleString()} a day`].filter(Boolean);
        const each = [key.visitor_per_minute && `${key.visitor_per_minute.toLocaleString()} a minute`, key.visitor_per_day && `${key.visitor_per_day.toLocaleString()} a day`].filter(Boolean);
        return {
            soon: !key.revoked && left !== null && left > 0 && left <= SOON,
            text: [
                uses(key.scopes), key.workspace_name, end,
                key.last_used_at ? `last used on ${day(key.last_used_at)}, ${key.total_requests.toLocaleString()} ${key.total_requests === 1 ? 'request' : 'requests'}` : 'never used',
                limits.length && `at most ${limits.join(' and ')}`,
                each.length && `for each visitor at most ${each.join(' and ')}`,
                !key.revoked && key.workspace_archived && 'stopped while the workspace is archived',
            ].filter(Boolean).join(' · '),
        };
    }

    const query = (path, params) => {
        const text = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
        return text ? `${path}?${text}` : path;
    };
    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);

    /** One line that says what became of something. */
    function teller() {
        const el = h('p', { class: 'keys-status', role: 'status' });
        const say = (text, bad = false) => {
            el.className = `keys-status${bad ? ' failed' : ''}`;
            el.textContent = text;
        };
        return { el, say };
    }

    /** The place where a new key is shown, until it is hidden. */
    function newKey() {
        const el = h('div', { class: 'keys-new', role: 'status' });
        const show = (key, at) => {
            const copied = h('span', { role: 'status' });
            const line = (name, text) => [h('span', {}, name), h('div', { class: 'keys-buttons' }, h('code', { tabindex: 0 }, text), button('Copy', async () => {
                try {
                    await navigator.clipboard.writeText(text);
                    copied.textContent = `${name} copied.`;
                } catch { copied.textContent = 'Not copied. Select the text instead.'; }
            }))];
            el.replaceChildren(
                h('strong', {}, `The key “${key.name}”. It is shown only now, so put it into the program or a password manager.`),
                ...line('Key', key.key), ...(at ? [...line('Address (base URL) for the OpenAI format', at), ...line('Address (base URL) for the Anthropic format', at.replace(/\/v1$/, ''))] : []),
                h('div', { class: 'keys-buttons' }, button('Hide', () => el.replaceChildren()), copied));
            el.scrollIntoView({ block: 'nearest' });
        };
        return { el, show };
    }

    /** The form for a new key. where: the workspaces it can be for, as [id, name]. */
    function makeForm({ where, max, send, cancel }) {
        const name = h('input', { type: 'text', required: true, maxlength: 100, placeholder: 'Name, for example: Editor on my laptop', 'aria-label': 'Name of the key' });
        const ticks = USES.map((use, i) => [h('input', { type: 'checkbox', checked: i === 0 }), use]);
        const place = h('select', { 'aria-label': 'Workspace' }, where.map(([id, text]) => h('option', { value: id }, text)));
        const long = h('select', { 'aria-label': 'How long it lasts' }, lengths(max).map(([days, text]) => h('option', { value: days, selected: days === 90 }, text)));
        const limit = (text, high) => h('input', { type: 'number', min: 1, max: high, placeholder: 'No limit', 'aria-label': text });
        const minute = limit('Requests a minute at most', 1000000);
        const daily = limit('Requests a day at most', 100000000);
        const eachMinute = limit('Requests a minute at most for each visitor', 1000000);
        const eachDay = limit('Requests a day at most for each visitor', 100000000);
        const said = teller();
        const submit = async (e) => {
            e.preventDefault();
            const scopes = [...new Set(ticks.filter(([tick]) => tick.checked).flatMap(([, use]) => use.scopes))];
            if (!scopes.length) return said.say('Choose what the key is for.', true);
            const body = { name: name.value.trim(), scopes, workspace_id: place.value };
            if (Number(long.value)) body.expires_in_days = Number(long.value);
            if (minute.value) body.quota_per_minute = Number(minute.value);
            if (daily.value) body.quota_per_day = Number(daily.value);
            if (eachMinute.value) body.visitor_per_minute = Number(eachMinute.value);
            if (eachDay.value) body.visitor_per_day = Number(eachDay.value);
            const wrong = await send(body);
            if (wrong) said.say(`Not made: ${wrong}`, true);
            return undefined;
        };
        return h('form', { class: 'keys-form', submit },
            name,
            ticks.map(([tick, use]) => h('label', {}, tick, h('span', {}, use.name, h('small', {}, use.about)))),
            h('div', { class: 'keys-buttons' }, where.length > 1 && h('label', {}, 'Workspace ', place), h('label', {}, 'How long ', long)),
            h('details', {}, h('summary', {}, 'Limits'),
                h('div', { class: 'keys-buttons' }, h('label', {}, 'Requests a minute ', minute), h('label', {}, 'Requests a day ', daily)),
                h('p', {}, 'For a website that has visitors of its own: how much one of them may ask. The website then has to say with each request who it is for, with an ID of its own.'),
                h('div', { class: 'keys-buttons' }, h('label', {}, 'A minute for each visitor ', eachMinute), h('label', {}, 'A day for each visitor ', eachDay))),
            h('div', { class: 'keys-buttons' }, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Make the key'), button('Cancel', cancel)),
            said.el);
    }

    /** The list of keys. mine: only the caller's. told(answer) hears what the caller may do. */
    function keyList({ call, mine, say, told }) {
        const filter = { q: '', ended: '' };
        let latest = 0; // the last question for the list: older answers are dropped
        const list = h('ul', { class: 'keys-list' });
        const more = h('div', {});

        function row(key, may) {
            const el = h('li', {});
            const revoke = async (e) => {
                e.preventDefault();
                const r = await call('POST', `/application-keys/${key.key_id}/revoke`, { reason: el.querySelector('form input').value.trim() });
                if (r.ok) await refresh();
                say(r.ok ? `The key “${key.name}” is revoked.` : `Not done: ${failure(r)}`, !r.ok);
            };
            const ask = () => {
                show(h('form', { class: 'keys-form', submit: revoke },
                    h('p', {}, h('strong', {}, `Revoke “${key.name}”?`), ' What uses it stops working at once. This can\'t be undone.'),
                    h('input', { type: 'text', maxlength: 500, placeholder: 'Why (optional)', 'aria-label': 'Why the key is revoked' }),
                    h('div', { class: 'keys-buttons' }, button('Go back', () => { show(); el.querySelector('button').focus(); }), h('button', { type: 'submit', class: 'btn btn-danger' }, 'Revoke it'))));
                el.querySelector('form input').focus();
            };
            const { text, soon } = facts(key);
            const show = (form) => el.replaceChildren(h('div', { class: 'keys-row' },
                h('span', {}, h('strong', {}, key.name), ' ', h('code', {}, `…${key.last4}`), !mine && h('span', {}, ` ${key.owner_kind === 'service_account' ? '⚙️' : '👤'} ${key.owner_name}`), h('small', { class: soon ? 'keys-soon' : '' }, text)),
                may && key.in_use && h('span', { class: 'keys-buttons' }, button('Revoke', ask))), form || '');
            show();
            return el;
        }

        async function refresh(after) {
            const now = ++latest;
            const r = await call('GET', query('/application-keys', { ...filter, mine: mine && 'true', after }));
            if (now !== latest) return; // something else was asked meanwhile
            if (!r.ok) {
                more.replaceChildren(button('Try again', () => refresh()));
                list.replaceChildren(h('li', { class: 'failed' }, failure(r)));
                return;
            }
            if (told) told(r.data);
            if (!after) list.replaceChildren();
            list.append(...r.data.keys.map((key) => row(key, mine || r.data.administers)));
            if (!after && !r.data.keys.length) list.append(h('li', {}, filter.q || filter.ended ? 'No key found.' : 'No API key yet.'));
            more.replaceChildren(r.data.many ? h('p', { class: 'keys-hint' }, 'Very many keys fit this. Type more of the name.') : '', r.data.next ? button('Show more', () => refresh(r.data.next)) : '');
        }

        const search = h('div', { class: 'keys-buttons keys-search' },
            h('input', { type: 'search', placeholder: mine ? 'Find a key by name or its last 4 characters' : 'Find by name, owner or the last 4 characters', 'aria-label': 'Find a key', input: (e) => { filter.q = e.target.value.trim(); refresh(); } }),
            h('label', {}, h('input', { type: 'checkbox', change: (e) => { filter.ended = e.target.checked ? 'true' : ''; refresh(); } }), ' Ended and revoked'));
        return { els: [search, list, more], refresh };
    }

    /** Makes a key for the body of the form. What went wrong, or ''. */
    async function make(call, body, shown, at) {
        const r = await call('POST', '/application-keys', body);
        if (r.ok) shown.show(r.data, at);
        return r.ok ? '' : failure(r);
    }

    // ─── Somebody's own keys ───
    function mine({ call }) {
        const { el: status, say } = teller();
        const shown = newKey();
        const making = h('div', {});
        let rights = null;

        const keys = keyList({
            call, mine: true, say, told: (may) => {
                const first = !rights;
                rights = may;
                if (first) offer();
            },
        });
        const offer = () => making.replaceChildren(rights.may_make ? button('New key', open, 'primary') : h('p', { class: 'keys-hint' }, 'Your administrator makes the API keys here. Ask them for one.'));

        async function open() {
            say('');
            const me = await call('GET', '/identity/me');
            if (!me.ok) return say(failure(me), true);
            const first = me.data.default_workspace_id;
            const where = Object.entries(me.data.workspace_names).sort(([a], [b]) => (b === first) - (a === first));
            if (!where.length) return say('You are in no workspace yet, so ask your administrator first.', true);
            making.replaceChildren(makeForm({
                where, max: rights.max_days, cancel: offer,
                send: async (body) => {
                    const wrong = await make(call, body, shown, rights.base_url);
                    if (!wrong) { offer(); await keys.refresh(); }
                    return wrong;
                },
            }));
            making.querySelector('input').focus();
            return undefined;
        }

        const box = h('section', { class: 'keys-admin card' },
            h('h3', {}, 'API keys'),
            h('p', { class: 'keys-hint' }, 'With a key, a program on your computer uses the AI of your organisation in your name. Make one for each program, so that you can revoke one without the others.'),
            making, shown.el, status, ...keys.els);
        box.refresh = () => { say(''); return keys.refresh(); };
        return box;
    }

    // ─── Every key, and the accounts for machines ───
    function panel({ call }) {
        const { el: status, say } = teller();
        const shown = newKey();
        const making = h('div', {});
        const accounts = h('ul', { class: 'keys-list' });
        const moreAccounts = h('div', {});
        let rights = {};
        const keys = keyList({ call, mine: false, say, told: (may) => { rights = may; } });

        function addForm() {
            const name = h('input', { type: 'text', required: true, maxlength: 100, placeholder: 'For example: Nightly report', 'aria-label': 'Name of the account for a machine' });
            return h('form', {
                class: 'keys-buttons', submit: async (e) => {
                    e.preventDefault();
                    const r = await call('POST', '/identity/service-accounts', { name: name.value.trim() });
                    if (r.ok) { name.value = ''; await machines(); }
                    say(r.ok ? `${r.data.name} is added. Now make a key for it.` : `Not done: ${failure(r)}`, !r.ok);
                },
            }, name, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Add account'));
        }

        function machine(account, may) {
            const el = h('li', {});
            const where = account.workspaces.map((w) => [w.workspace_id, w.name]);
            const show = (form) => el.replaceChildren(h('div', { class: 'keys-row' },
                h('span', {}, h('strong', {}, account.name), h('small', {}, where.map(([, name]) => name).join(', ') || 'in no workspace')),
                may && h('span', { class: 'keys-buttons' }, where.length > 0 && button('New key', key), button('Close account', close))), form || '');
            const back = () => { show(); el.querySelector('button').focus(); };
            function key() {
                show(makeForm({
                    where, max: rights.max_days, cancel: back,
                    send: async (body) => {
                        const wrong = await make(call, { ...body, principal_id: account.principal_id }, shown, rights.base_url);
                        if (!wrong) { show(); await keys.refresh(); }
                        return wrong;
                    },
                }));
                el.querySelector('form input').focus();
            }
            function close() {
                const why = h('input', { type: 'text', maxlength: 500, placeholder: 'Why (optional)', 'aria-label': 'Why the account is closed' });
                show(h('form', {
                    class: 'keys-form', submit: async (e) => {
                        e.preventDefault();
                        const r = await call('POST', `/identity/service-accounts/${account.principal_id}/disable`, { reason: why.value.trim() });
                        if (r.ok) await box.refresh();
                        say(r.ok ? `The account ${account.name} is closed, and its keys are revoked.` : `Not done: ${failure(r)}`, !r.ok);
                    },
                }, h('p', {}, h('strong', {}, `Close the account ${account.name}?`), ' All its keys stop at once, for good.'),
                why, h('div', { class: 'keys-buttons' }, button('Go back', back), h('button', { type: 'submit', class: 'btn btn-danger' }, 'Close the account'))));
                why.focus();
            }
            show();
            return el;
        }

        async function machines(after) {
            const r = await call('GET', query('/identity/service-accounts', { after }));
            if (!r.ok) {
                accounts.replaceChildren(h('li', { class: 'failed' }, failure(r)));
                return;
            }
            const { service_accounts: found, next, may_change: may } = r.data;
            if (may && !making.firstChild) making.replaceChildren(addForm());
            if (!after) accounts.replaceChildren();
            accounts.append(...found.map((a) => machine(a, may)));
            if (!after && !found.length) accounts.append(h('li', {}, 'No account for a machine yet.'));
            moreAccounts.replaceChildren(next ? button('Show more', () => machines(next)) : '');
        }

        const box = h('section', { class: 'keys-admin card' },
            h('h3', {}, 'API keys'),
            h('p', { class: 'keys-hint' }, 'With a key, a program uses the AI of your organisation. People make keys for themselves on the page “My API keys”, or in the Launcher under “Connect apps”. How long a key can last, and whether people can make them, is under Settings.'),
            shown.el, status,
            h('h4', {}, 'Accounts for machines'),
            h('p', { class: 'keys-hint' }, 'For a program that belongs to nobody in particular, such as a server. It can use its keys and nothing else.'),
            making, accounts, moreAccounts,
            h('h4', {}, 'Every key'), ...keys.els);
        box.refresh = async () => {
            say('');
            await Promise.all([keys.refresh(), machines()]);
        };
        return box;
    }

    const api = { facts, lengths, mine, panel, uses };
    root.KeysAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
