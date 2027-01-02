// =============================================================================
// FILE: launcher/connections-admin.js
// PURPOSE:
//   The organisation's business systems, such as its ERP or CRM (#267,
//   src/core/routes/connections.py): connect one, choose what the AI may ask
//   it and for whom, test it, and give it a new key. For the Launcher's
//   Settings and the Coordinator's admin console:
//     ConnectionsAdmin.panel({ call })
//     ConnectionsAdmin.mine({ call })   for everybody: their own access to the
//                                       systems that are asked as each person
//                                       (#844), on the page /keys and under
//                                       Connect apps
//   The image of the web pages holds a copy of this file,
//   connections-admin.css and dom.js.
//
//   A key goes to the Coordinator once, when it is typed in. No answer ever
//   holds one, so nothing here can show it.
//
//   What a system can be asked comes from the Coordinator, and so does the
//   list of the kinds of system: a new one needs no change here, only a
//   nicer name under KINDS.
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. The Coordinator decides what is allowed; its answer
//   also says whether the caller may change something.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const KINDS = {
        odoo: {
            name: 'Odoo',
            key: 'In Odoo, add a user for the AI that may only read what the AI should see. Sign in as that user and make an API key under My Profile, Account Security. Odoo lets a key last three months at most.',
            mine: 'In Odoo, open My Profile, Account Security, and make an API key. It lasts three months at most.',
        },
        // secret: what the key is called there. needs: it doesn't work without the database and the user name.
        postgresql: {
            name: 'PostgreSQL database',
            key: 'Give the AI an account of its own that can only read, and only the views that it may see. One that could change anything is refused.',
            mine: 'The password of your own account in this database. The account may only be able to read.',
            address: 'postgresql://', secret: 'Password', needs: true,
        },
        // web: it searches the web for the chat (#283) and is no business system. keyless: it may need no key.
        'web-searxng': {
            name: 'Web search of your own (SearXNG)', web: true, keyless: true,
            key: 'Only if your SearXNG asks for one. Its settings must allow the format json (search.formats). It asks the search engines, so read their terms.',
        },
        'web-brave': {
            name: 'Web search at Brave', web: true,
            key: 'Its address is api.search.brave.com. The key is that of your contract for the Brave Search API. Read there how long they keep the questions.',
        },
    };
    const PLACES = [['own', 'On our own computers'], ['cloud', 'At a provider, over the internet']];
    const RIGHTS = [['one', 'Those of the key that is connected here, for everybody'], ['each', 'Those of each person']];
    const DAY = 24 * 3600 * 1000;
    const SOON = 14; // days before the end from which it stands out

    /** Why it was not done, for a person. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
    }

    /** A name for the Coordinator, made of the title: "Our ERP" is our-erp, and our-erp-2 when that is taken. */
    function nameFrom(title, taken) {
        const plain = title.normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '-').slice(0, 55).replace(/^-+|-+$/g, '');
        const base = !plain || /^(check|nettrades|own)-/.test(plain) ? `system${plain && `-${plain}`}` : plain;
        let name = base;
        for (let i = 2; taken.includes(name); i += 1) name = `${base}-${i}`;
        return name;
    }

    /** How a connection is, in a few words: [text, whether somebody has to look at it]. */
    function state(c, now = Date.now()) {
        const left = c.key_ends_on ? Date.parse(c.key_ends_on) / DAY - Math.floor(now / DAY) : null;
        if (c.status === 'failed') return [`Doesn't answer: ${c.last_test_error}`, true];
        if (left !== null && left < 0) return ['Its key has ended', true];
        if (left !== null && left <= SOON) return [`Its key ends ${left === 0 ? 'today' : `in ${left === 1 ? '1 day' : `${left} days`}`}`, true];
        if (!c.capabilities.length) return ['Nothing may be asked yet', true];
        return c.enabled ? ['On', false] : ['Switched off', false];
    }

    const RESULTS = { works: ['✓', 'works'], failed: ['✗', 'fails'], not_known: ['–', 'not known yet'] };

    /** Where a connection that doesn't work ends, what is wrong and what to do
     *  (src/core/connection_steps.py). null: nobody knows. Also for mail-admin.js. */
    function problem(p) {
        if (!p) return null;
        return h('div', { class: 'connections-problem' },
            h('p', {}, h('strong', {}, p.wrong), ' ', p.todo),
            h('ol', { 'aria-label': 'How far the connection came' }, p.steps.map((s) => {
                const [sign, says] = RESULTS[s.result] || RESULTS.not_known;
                return h('li', { class: s.result === 'failed' ? 'connections-look' : '' }, h('span', { 'aria-hidden': 'true' }, `${sign} `), s.title, h('span', { class: 'connections-says' }, `: ${says}`));
            })));
    }

    const searches = (kind) => Boolean(KINDS[kind] && KINDS[kind].web);
    const secretName = (kind) => (KINDS[kind] && KINDS[kind].secret) || 'API key';
    const kindName = (kind) => (KINDS[kind] ? KINDS[kind].name : kind);
    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);
    const field = (label, input, hint) => h('label', { class: 'connections-field' }, h('span', {}, label), input, hint && h('small', {}, hint));

    // ─── The views of a database ───
    // The open ones first, then what the search finds. A view that is ticked has
    // no column yet: each is chosen, or all of them with one press.
    // Gives { el, chosen() }: what is open, or a text with what is missing.
    function viewsForm(c, call) {
        const open = new Map(Object.entries(c.views || {}).map(([view, v]) => [view, { about: v.about, all: v.columns, ticked: new Set(Object.keys(v.columns)) }]));
        const list = h('div', { class: 'connections-views' });
        const said = h('small', { role: 'status' });
        const search = h('input', { type: 'search', maxlength: 100, placeholder: 'Find a view', 'aria-label': 'Find a view' });

        function entry(view, v) {
            const inside = h('div', { class: 'connections-view' });
            const show = () => {
                const now = open.get(view);
                if (!now) { inside.replaceChildren(); return; }
                const ticks = Object.entries(now.all).map(([column, type]) => h('label', {}, h('input', {
                    type: 'checkbox', checked: now.ticked.has(column), change: (e) => { if (e.target.checked) now.ticked.add(column); else now.ticked.delete(column); },
                }), h('span', {}, ` ${column} `, h('small', { class: 'connections-type' }, type))));
                inside.replaceChildren(
                    field('What it holds', h('input', { type: 'text', maxlength: 300, value: now.about, input: (e) => { now.about = e.target.value; } }), 'The AI reads this to choose the right view.'),
                    h('div', { class: 'connections-ticks', role: 'group', 'aria-label': `Columns of ${view}` }, ticks),
                    h('div', { class: 'connections-buttons' }, button('All columns', () => { for (const column of Object.keys(now.all)) now.ticked.add(column); show(); })));
            };
            show();
            return h('div', { 'data-view': view }, h('label', {}, h('input', {
                type: 'checkbox', checked: open.has(view),
                change: (e) => {
                    if (e.target.checked) open.set(view, { about: v.about.split('\n')[0].slice(0, 300), all: v.columns, ticked: new Set() }); else open.delete(view);
                    show();
                },
            }), h('span', {}, ` ${view}`, v.about && h('small', {}, v.about))), inside);
        }

        let looked = 0;
        async function look() {
            const mine = ++looked;
            said.textContent = 'Looking…';
            const r = await call('GET', `/connections/${c.name}/views?q=${encodeURIComponent(search.value.trim())}`);
            if (mine !== looked) return; // something else was typed meanwhile
            const found = r.ok ? r.data.views : [];
            // A column that isn't open is known only from the database.
            for (const v of found) if (open.has(v.view)) open.get(v.view).all = { ...open.get(v.view).all, ...v.columns };
            list.replaceChildren(...[...open].map(([view, v]) => entry(view, v)), ...found.filter((v) => !open.has(v.view)).map((v) => entry(v.view, v)));
            said.textContent = !r.ok ? `The other views can't be shown: ${failure(r)}` : r.data.more ? 'There are more. Type a part of the name.' : found.length || open.size ? '' : 'The account can read no view with this name.';
        }
        let typing;
        search.addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(look, 250); });
        look();
        return {
            el: h('fieldset', {}, h('legend', {}, 'The views that the AI may ask'), search, list, said),
            chosen() {
                const none = [...open].find(([, v]) => !v.ticked.size);
                if (none) return `Choose at least one column of ${none[0]}.`;
                return Object.fromEntries([...open].map(([view, v]) => [view, { about: v.about.trim(), columns: Object.keys(v.all).filter((column) => v.ticked.has(column)) }]));
            },
        };
    }

    function panel({ call }) {
        let has = { connections: [], kinds: [], capabilities: {}, workspace_names: {}, may_change: false };
        const status = h('p', { class: 'connections-status', role: 'status' });
        const making = h('div', {});
        const list = h('ul', { class: 'connections-list' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const changes = (capability) => Boolean(has.capabilities[capability] && has.capabilities[capability].changes);
        const about = (capability) => (has.capabilities[capability] ? has.capabilities[capability].about : capability);

        // ─── The address with the key ───
        // of: the connection that gets a new key; without it, a new connection.
        function accessForm({ of, send, cancel }) {
            const text = (more) => h('input', { type: 'text', autocomplete: 'off', spellcheck: false, ...more });
            const title = text({ required: true, maxlength: 100, placeholder: 'For example: Our ERP' });
            const kind = h('select', {}, has.kinds.map((k) => h('option', { value: k }, kindName(k))));
            const endpoint = text({ type: 'url', required: true, maxlength: 500, placeholder: 'https://', value: of ? of.endpoint : '' });
            const key = text({ type: 'password', autocomplete: 'new-password', required: true, minlength: 8, maxlength: 4096 });
            const ends = h('input', { type: 'date' });
            const database = text({ maxlength: 100 });
            const user = text({ maxlength: 200 });
            const ca = h('textarea', { rows: 3, maxlength: 20000, spellcheck: false, placeholder: '-----BEGIN CERTIFICATE-----' });
            const place = h('select', {}, PLACES.map(([value, name]) => h('option', { value }, name)));
            const help = h('small', {});
            const secret = h('span', {});
            const account = [field('Database', database), field('User name', user)];
            const needed = h('div', { class: 'connections-needed' });
            const others = h('div', { class: 'connections-needed' });
            const explain = () => {
                const k = KINDS[of ? of.kind : kind.value] || {};
                help.textContent = k.key || '';
                secret.textContent = secretName(of ? of.kind : kind.value);
                endpoint.placeholder = k.address || 'https://';
                key.required = !k.keyless;
                if (k.web) help.append(' First allow it under Settings, The web. The questions that people type in a web chat leave the organisation, wherever this service runs.');
                database.required = user.required = Boolean(k.needs);
                database.placeholder = k.needs ? '' : 'When the address has several';
                user.placeholder = k.needs ? '' : 'For Odoo 18 and older: the user whose key it is';
                (k.needs ? needed : others).append(...account);
            };
            kind.addEventListener('change', explain);
            explain();
            const go = h('button', { type: 'submit', class: 'btn btn-primary' }, of ? 'Use this key' : 'Connect');
            const said = h('p', { class: 'connections-status failed', role: 'status' });
            const submit = async (e) => {
                e.preventDefault();
                const body = { kind: of ? of.kind : kind.value, endpoint: endpoint.value.trim(), api_key: key.value.trim() };
                for (const [name, input] of [['database', database], ['user', user], ['ca', ca], ['key_ends_on', ends]]) {
                    if (input.value.trim()) body[name] = input.value.trim();
                }
                if (!of) Object.assign(body, { title: title.value.trim(), place: place.value, name: nameFrom(title.value, has.connections.map((c) => c.name)) });
                go.disabled = true;
                said.textContent = '';
                say('Trying it…');
                const wrong = await send(body);
                go.disabled = false;
                if (wrong) { say(''); said.textContent = `Not connected: ${wrong}`; }
            };
            return h('form', { class: 'connections-form', submit },
                !of && field('Name', title),
                !of && has.kinds.length > 1 && field('What it is', kind),
                field('Address', endpoint),
                !of && field('Where it runs', place, 'In the mode 100% Sovereign AI only systems on your own computers are asked. A web search has its own setting instead.'),
                needed,
                h('label', { class: 'connections-field' }, secret, key, help),
                field('The key ends on (optional)', ends, 'Administrators are told 14 days and 3 days before.'),
                h('details', {}, h('summary', {}, 'More, when the system needs it'),
                    others,
                    field('Certificate', ca, 'When its certificate comes from your organisation, the certificate of that authority (PEM).')),
                h('div', { class: 'connections-buttons' }, go, button('Cancel', cancel)), said);
        }

        // ─── What may be asked, and for whom ───
        function useForm(c, { cancel }) {
            const title = h('input', { type: 'text', required: true, maxlength: 100, value: c.title });
            const ticks = Object.entries(c.available).map(([capability, why]) => [capability, why,
                h('input', { type: 'checkbox', disabled: why !== '', checked: why === '' && c.capabilities.includes(capability) })]);
            const part = (legend, which, hint) => {
                const mine = ticks.filter(([capability]) => which(capability));
                return mine.length > 0 && h('fieldset', {}, h('legend', {}, legend), hint && h('small', {}, hint),
                    mine.map(([capability, why, tick]) => h('label', {}, tick, h('span', {}, ` ${about(capability)}`, why && h('small', {}, `Not possible: ${why}`)))));
            };
            // A database is asked through its open views, and has nothing else to tick.
            const views = 'data.views.query' in c.available ? viewsForm(c, call) : null;
            const chosen = new Map((c.workspaces || []).map((id) => [id, has.workspace_names[id] || id]));
            const some = h('select', {}, h('option', { value: '' }, 'Every workspace'), h('option', { value: 'some', selected: c.workspaces !== null }, 'Only these workspaces'));
            const rights = h('select', {}, RIGHTS.map(([value, name]) => h('option', { value, selected: c.asks_as === value }, name)));
            const on = h('input', { type: 'checkbox', checked: c.enabled || !c.capabilities.length });
            const said = h('p', { class: 'connections-status failed', role: 'status' });

            // The chosen ones first, then what the search finds.
            const boxes = h('div', { class: 'connections-ticks' });
            const search = h('input', { type: 'search', placeholder: 'Find a workspace', 'aria-label': 'Find a workspace' });
            const where = h('div', {}, search, boxes);
            let looked = 0;
            const look = async () => {
                where.hidden = !some.value;
                if (!some.value) return;
                const mine = ++looked;
                const r = await call('GET', `/workspaces?q=${encodeURIComponent(search.value.trim())}`);
                if (mine !== looked) return; // something else was typed meanwhile
                if (!r.ok) { said.textContent = failure(r); return; }
                const found = r.data.workspaces.map((w) => [w.workspace_id, w.name]).filter(([id]) => !chosen.has(id));
                boxes.replaceChildren(...[...chosen, ...found].map(([id, name]) => h('label', {},
                    h('input', { type: 'checkbox', checked: chosen.has(id), change: (e) => { if (e.target.checked) chosen.set(id, name); else chosen.delete(id); } }), ` ${name}`)),
                r.data.next ? h('small', {}, 'There are more. Type a part of the name.') : '');
            };
            some.addEventListener('change', look);
            search.addEventListener('input', look);
            look();

            const submit = async (e) => {
                e.preventDefault();
                const workspaces = some.value ? [...chosen.keys()] : null;
                if (workspaces && !workspaces.length) { said.textContent = 'Choose at least one workspace.'; return; }
                const opened = views && views.chosen();
                if (typeof opened === 'string') { said.textContent = opened; return; }
                const r = await call('PUT', `/connections/${c.name}`, {
                    ...(views ? { views: opened } : {}),
                    title: title.value.trim(), workspaces, enabled: on.checked, asks_as: rights.value,
                    capabilities: ticks.filter(([, why, tick]) => (views ? why === '' && Object.keys(opened).length : tick.checked)).map(([capability]) => capability),
                });
                if (!r.ok) { said.textContent = `Not saved: ${failure(r)}`; return; }
                await box.refresh();
                say('Saved.');
            };
            return h('form', { class: 'connections-form', submit },
                field('Name', title),
                views ? views.el : part(searches(c.kind) ? 'What people may search in a web chat' : 'What the AI may ask', (capability) => !changes(capability)),
                part('What the AI may change', changes, 'Only for a person in the Launcher, who sees each change and has to allow it. With one key for everybody, people can change here what they may not change in the system itself; with the rights of each person they can\'t.'),
                field('For whom', some), where,
                !searches(c.kind) && field('With whose rights', rights, 'With those of each person: everybody gives a key of their own once, on the page with their API keys, and gets only what they may see in that system. The key here is then only for testing.'),
                h('label', {}, on, ' Switched on'),
                h('div', { class: 'connections-buttons' }, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Save'), button('Cancel', cancel)), said);
        }

        // ─── One of them ───
        function row(c) {
            const el = h('li', { 'data-name': c.name });
            const [text, look] = state(c);
            const show = (form) => el.replaceChildren(h('div', { class: 'connections-row' },
                h('span', {}, h('strong', {}, c.title), ' ', h('span', { class: look ? 'connections-look' : '' }, text),
                    h('small', {}, `${kindName(c.kind)} ${c.version} · ${c.endpoint}${c.place === 'own' ? '' : ' · at a provider'}`),
                    c.capabilities.length > 0 && h('small', {}, `${c.views && Object.keys(c.views).length ? `Open views: ${Object.keys(c.views).join(', ')}` : [['May be asked for: ', (n) => !changes(n)], ['May be changed, when a person allows it: ', changes]].map(([says, which]) => [says, c.capabilities.filter(which).map(about).join(', ')]).filter(([, names]) => names).map((all) => all.join('')).join(' · ')} · ${c.workspaces ? c.workspaces.map((id) => has.workspace_names[id] || id).join(', ') : 'every workspace'}${c.asks_as === 'each' ? ' · with the rights of each person' : ''}`),
                    c.last_test_at && h('small', {}, `Tested on ${new Date(c.last_test_at).toLocaleString()}`)),
                h('span', { class: 'connections-buttons' },
                    has.may_test && button('Test', test),
                    has.may_change && [button('Change', () => open(useForm(c, { cancel: back }))), button('New key', renew), button('Remove', remove)])), c.status === 'failed' ? problem(c.problem) || '' : '', form || '');
            const back = () => { show(); el.querySelector('button').focus(); };
            const open = (form) => {
                show(form);
                form.querySelector('input, button').focus();
            };
            async function test() {
                say('Testing…');
                const r = await call('POST', `/connections/${c.name}/test`);
                await box.refresh();
                say(!r.ok ? `Not tested: ${failure(r)}` : r.data.status === 'ok' ? `${c.title} answers.` : `${c.title} doesn't answer: ${r.data.last_test_error}`, !r.ok || r.data.status !== 'ok');
            }
            const renew = () => open(accessForm({
                of: c, cancel: back,
                send: async (body) => {
                    const r = await call('PUT', `/connections/${c.name}/access`, body);
                    if (!r.ok) return `${failure(r)}. The key from before stays in use.`;
                    await box.refresh();
                    say(`${c.title} uses the new key.`);
                    return '';
                },
            }));
            const remove = () => open(h('form', {
                class: 'connections-form', submit: async (e) => {
                    e.preventDefault();
                    const r = await call('DELETE', `/connections/${c.name}`);
                    if (r.ok) await box.refresh();
                    say(r.ok ? `${c.title} is removed. Now delete its key in that system too.` : `Not removed: ${failure(r)}`, !r.ok);
                },
            }, h('p', {}, h('strong', {}, `Remove “${c.title}”?`), ' The AI can\'t ask it any more, and its key is forgotten. Nothing changes in the system itself.'),
            h('div', { class: 'connections-buttons' }, button('Go back', back), h('button', { type: 'submit', class: 'btn btn-danger' }, 'Remove it'))));
            show();
            el.use = () => open(useForm(c, { cancel: back }));
            return el;
        }

        const offer = () => making.replaceChildren(has.may_change && has.kinds.length ? button('Connect a system', () => {
            say('');
            making.replaceChildren(accessForm({
                cancel: offer,
                send: async (body) => {
                    const r = await call('POST', '/connections', body);
                    if (!r.ok) return failure(r);
                    await box.refresh();
                    say(`${r.data.title} is connected. Now choose what the AI may ask it.`);
                    const made = [...list.children].find((el) => el.dataset.name === r.data.name);
                    if (made) made.use();
                    return '';
                },
            }));
            making.querySelector('input').focus();
        }, 'primary') : '');

        const box = h('section', { class: 'connections-admin card' },
            h('h3', {}, 'Business systems'),
            h('p', { class: 'connections-hint' }, 'Connect your ERP, your CRM or a database with your figures, and the AI can look things up there. It changes something only where you allow that, and only when a person says yes to it. You choose what it may ask, and for which workspaces. Everything here also works without one.'),
            making, status, list);
        box.refresh = async () => {
            say('');
            const r = await call('GET', '/connections');
            if (!r.ok) {
                list.replaceChildren(h('li', { class: 'failed' }, failure(r)));
                return;
            }
            has = r.data;
            offer();
            list.replaceChildren(...has.connections.map(row));
            if (!has.connections.length) list.append(h('li', {}, 'No system is connected.'));
            if (has.problem) say(`The part that asks business systems doesn't work: ${has.problem}`, true);
        };
        return box;
    }

    /** Whether somebody's own access works, in a few words: [text, whether they have to do something]. */
    function mineState(c, now = Date.now()) {
        if (!c.connected_at) return ['Not connected yet', true];
        if (c.moved) return ['Its address has changed. Connect again', true];
        return state({ ...c, status: 'ok', capabilities: [''], enabled: true }, now).map((v) => (v === 'On' ? 'Connected' : v));
    }

    // ─── Somebody's own access ───
    // Nothing is there until a system is asked as each person.
    function mine({ call }) {
        const status = h('p', { class: 'connections-status', role: 'status' });
        const list = h('ul', { class: 'connections-list' });
        const say = (text, bad = false) => { status.className = `connections-status${bad ? ' failed' : ''}`; status.textContent = text; };

        function row(c) {
            const el = h('li', { 'data-name': c.name });
            const [text, look] = mineState(c);
            const show = (form) => el.replaceChildren(h('div', { class: 'connections-row' },
                h('span', {}, h('strong', {}, c.title), ' ', h('span', { class: look ? 'connections-look' : '' }, text), h('small', {}, `${kindName(c.kind)} · ${c.endpoint}`)),
                h('span', { class: 'connections-buttons' }, button(c.connected_at ? 'New key' : 'Connect', open, c.connected_at ? 'secondary' : 'primary'), c.connected_at && button('Remove', remove))), form || '');
            const back = () => { show(); el.querySelector('button').focus(); };
            function open() {
                const key = h('input', { type: 'password', autocomplete: 'new-password', required: true, minlength: 8, maxlength: 4096 });
                const needs = Boolean(KINDS[c.kind] && KINDS[c.kind].needs);
                const user = h('input', { type: 'text', autocomplete: 'off', spellcheck: false, maxlength: 200, required: needs });
                const ends = h('input', { type: 'date' });
                const said = h('p', { class: 'connections-status failed', role: 'status' });
                const go = h('button', { type: 'submit', class: 'btn btn-primary' }, 'Connect');
                const submit = async (e) => {
                    e.preventDefault();
                    const body = { api_key: key.value.trim() };
                    if (user.value.trim()) body.user = user.value.trim();
                    if (ends.value) body.key_ends_on = ends.value;
                    go.disabled = true;
                    said.textContent = '';
                    say('Trying it…');
                    const r = await call('PUT', `/my-connections/${c.name}`, body);
                    go.disabled = false;
                    if (!r.ok) { say(''); said.textContent = `Not connected: ${failure(r)}`; return; }
                    await box.refresh();
                    say(`The AI can look things up in ${c.title} for you now.`);
                };
                show(h('form', { class: 'connections-form', submit },
                    needs && field('User name', user),
                    h('label', { class: 'connections-field' }, h('span', {}, needs ? 'Your password' : 'Your API key'), key, KINDS[c.kind] && h('small', {}, KINDS[c.kind].mine)),
                    field('The key ends on (optional)', ends, 'You are told 14 days and 3 days before.'),
                    !needs && h('details', {}, h('summary', {}, 'More, when the system needs it'), field('User name', user, 'For Odoo 18 and older: your user name there.')),
                    h('div', { class: 'connections-buttons' }, go, button('Cancel', back)), said));
                key.focus();
            }
            async function remove() {
                const r = await call('DELETE', `/my-connections/${c.name}`);
                if (r.ok) await box.refresh();
                say(r.ok ? `Your key for ${c.title} is forgotten. Now delete it in that system too.` : `Not removed: ${failure(r)}`, !r.ok);
            }
            show();
            return el;
        }

        const box = h('section', { class: 'connections-admin card', hidden: true },
            h('h3', {}, 'My business systems'),
            h('p', { class: 'connections-hint' }, 'The AI looks things up in these with your own rights, so you see there what you may see. It changes nothing without your yes. Your key goes into the vault, and nobody can read it again.'),
            status, list);
        box.refresh = async () => {
            const r = await call('GET', '/my-connections');
            // A Coordinator of before has none of this, and most people have no such system.
            const all = r.ok ? r.data.connections : [];
            list.replaceChildren(...all.map(row));
            box.hidden = !all.length;
        };
        return box;
    }

    const api = { mine, mineState, nameFrom, panel, problem, state };
    root.ConnectionsAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
