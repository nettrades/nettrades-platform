// =============================================================================
// FILE: launcher/first-page.js
// PURPOSE:
//   What people see at the Coordinator's address (#507,
//   src/core/first_page.py): the sign-in with the organisation's name, logo
//   and welcome text, a page of its own, or another address. The Launcher
//   shows it in Settings when it administers a Coordinator, and the
//   Coordinator's admin console shows the same panel: its image holds a copy
//   of this file, first-page.css and dom.js.
//
//   What is typed for one choice stays when another one is made, also after
//   it is saved. The Coordinator checks everything once more, and its answer
//   is shown.
//
//   The panel asks the Coordinator through call(method, path, body), which
//   the page provides: a promise of { ok, status, data }, with an error for a
//   person when the Coordinator didn't answer.
//
//   Loaded as a plain script after dom.js (FirstPage); the tests load the
//   functions without a page through module.exports.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const MAX_PAGE = 2 * 1024 * 1024;
    const MAX_LOGO = 512 * 1024;
    const CHOICES = [
        ['nettrades', 'Sign-in', 'Your name, logo and welcome text with a button to sign in. Then the chat opens.'],
        ['page', 'Your own page', 'One HTML file with its styles and pictures inside it. Scripts in it do not run.'],
        ['address', 'Another address', 'The browser goes on to it, for example to your website.'],
    ];

    /** The bytes of a file as base64. */
    function base64(bytes) {
        let text = '';
        for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
        return btoa(text);
    }

    /** An HTML file: { page } or { error }. */
    function readPage(bytes) {
        if (bytes.length > MAX_PAGE) return { error: 'The file is larger than 2 MB.' };
        try {
            return { page: new TextDecoder('utf-8', { fatal: true }).decode(bytes) };
        } catch {
            return { error: 'The file is not a text file in UTF-8.' };
        }
    }

    /** A picture: { logo } or { error }. The Coordinator checks which kind it is. */
    function readLogo(bytes) {
        return bytes.length > MAX_LOGO ? { error: 'The picture is larger than 512 KB.' } : { logo: base64(bytes) };
    }

    /** What differs from the saved one, with its version: what is sent. */
    function changes(saved, draft) {
        const different = Object.entries(draft).filter(([k, v]) => v !== saved[k]);
        return different.length ? { version: saved.version, ...Object.fromEntries(different) } : null;
    }

    const size = (text) => `${Math.max(1, Math.round(text.length / 1024))} KB`;

    function panel({ call }) {
        const content = h('div', {});
        const status = h('p', { class: 'first-page-status', role: 'status' });
        const box = h('section', { class: 'first-page card' },
            h('h3', {}, 'First page'),
            h('p', { class: 'first-page-hint' }, "What people see at your Coordinator's address. The chat at /chat and this administration at /admin always work."),
            content, status);
        let saved = null;
        let draft = {};

        const say = (text, bad = false) => {
            status.className = `first-page-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const failure = (r) => {
            const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
            return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
        };
        const button = (text, click, kind = 'secondary', off = false) => h('button', { type: 'button', class: `btn btn-${kind}`, click, disabled: off }, text);

        /** A field whose text goes into the draft. */
        function field(key, label, tag, more) {
            const id = `first-page-${key}`;
            const el = h(tag, { id, ...more, input: () => { draft[key] = el.value; refreshSave(); } });
            el.value = draft[key];
            return h('div', { class: 'first-page-field' }, h('label', { for: id }, label), el);
        }

        /** A button that opens a file and puts it into the draft. */
        function file(key, label, accept, read) {
            const id = `first-page-${key}`;
            const el = h('input', {
                type: 'file', id, accept,
                change: async () => {
                    if (!el.files[0]) return;
                    const got = read(new Uint8Array(await el.files[0].arrayBuffer()));
                    if (got.error) return say(got.error, true);
                    Object.assign(draft, got);
                    show();
                },
            });
            return h('div', { class: 'first-page-field' }, h('label', { for: id }, label), el);
        }

        const parts = {
            nettrades: () => [
                field('name', "Your organisation's name", 'input', { type: 'text', maxlength: 80, placeholder: 'NETTRADES' }),
                field('welcome', 'Welcome text', 'textarea', { maxlength: 1000, rows: 3 }),
                file('logo', 'Logo (PNG, JPEG or WebP, up to 512 KB)', 'image/png,image/jpeg,image/webp', readLogo),
                draft.logo && h('div', { class: 'first-page-logo' },
                    h('img', { src: `data:${saved.logo === draft.logo ? saved.logo_type : 'image/png'};base64,${draft.logo}`, alt: 'Your logo' }),
                    button('Remove the logo', () => { draft.logo = null; show(); })),
            ],
            page: () => [
                h('p', { class: 'first-page-hint' }, draft.page ? `Your page: ${size(draft.page)}.` : 'No page yet.'),
                file('page', draft.page ? 'Replace it (HTML, up to 2 MB)' : 'Your page (HTML, up to 2 MB)', '.html,.htm,text/html', readPage),
            ],
            address: () => [
                field('address', 'Address', 'input', { type: 'text', maxlength: 2000, placeholder: 'https://', inputmode: 'url', autocomplete: 'off', spellcheck: 'false' }),
            ],
        };

        const save = button('Save', async () => {
            const body = changes(saved, draft);
            save.disabled = true;
            say('Saving…');
            const r = await call('PUT', '/first-page', body);
            if (!r.ok) {
                refreshSave();
                return say(r.status === 409 ? 'Not saved: somebody else changed the first page meanwhile. Open this page again.' : `Not saved: ${failure(r)}`, true);
            }
            load(r.data);
            return say('Saved. Visitors see it within a few seconds.');
        }, 'primary');
        const refreshSave = () => { save.disabled = !changes(saved, draft); say(''); };

        function show() {
            content.replaceChildren(
                h('fieldset', {}, h('legend', {}, 'People see'),
                    CHOICES.map(([value, name, about]) => h('label', { class: 'first-page-choice' },
                        h('input', { type: 'radio', name: 'first-page-choice', value, checked: draft.choice === value, change: () => { draft.choice = value; show(); content.querySelector(':checked').focus(); } }),
                        h('span', {}, h('strong', {}, name), h('small', {}, about))))),
                ...h('div', {}, parts[draft.choice]()).childNodes,
                save);
            refreshSave();
        }

        function load(page) {
            saved = page;
            const { choice, name, welcome, address, page: own, logo } = page;
            draft = { choice, name, welcome, address, page: own, logo };
            show();
        }

        box.refresh = async () => {
            const r = await call('GET', '/first-page');
            say('');
            if (r.ok) return load(r.data);
            return content.replaceChildren(h('p', { class: 'failed' }, failure(r)), button('Try again', box.refresh));
        };
        content.append(h('p', {}, 'Loading…'));
        return box;
    }

    const api = { base64, changes, panel, readLogo, readPage };
    root.FirstPage = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
