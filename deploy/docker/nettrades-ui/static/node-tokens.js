// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/node-tokens.js
// PURPOSE:
//   The tokens with which computers join this Coordinator (#272, ADR-048), on
//   the tab Nodes of the admin console: the open ones, a new one, revoking.
//   Each lets one computer join, once.
//
//   A token is in one answer of the Coordinator only. The page shows it until
//   it is hidden, and keeps it nowhere. The Launcher has its own tab for this
//   (launcher/enrolment-tokens.js), where the token stays out of the page
//   until it is shown.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */
/* exported nodeTokens */
'use strict';

const NODE_ROLES = { rpc_worker: 'GPU worker: runs big models together with others', inference_server: 'Answers with a model of its own' };
const TOKEN_LASTS = [[3600, '1 hour'], [24 * 3600, '1 day'], [7 * 24 * 3600, '7 days']];

/** call(method, path, body) asks the Coordinator: { ok, status, data, error }. */
function nodeTokens(call) {
    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);
    const why = (r) => (typeof r.data?.detail === 'string' ? r.data.detail : r.error || 'the Coordinator gave no answer');
    const list = h('div', {});
    const made = h('div', { class: 'token-new', role: 'status' });
    const status = h('p', { class: 'hint', role: 'status' });
    const say = (text, bad = false) => { status.textContent = text; status.className = bad ? 'hint failed' : 'hint'; };

    const role = h('select', { 'aria-label': 'What the computer does' }, Object.entries(NODE_ROLES).map(([value, text]) => h('option', { value }, text)));
    const lasts = h('select', { 'aria-label': 'How long the token can be used' }, TOKEN_LASTS.map(([value, text]) => h('option', { value, selected: value === 24 * 3600 }, text)));

    /** The new token, with what to do with it. */
    function show({ id, token, join_token: join, ca_pin: pin }) {
        const secret = join || token;
        const copied = h('span', { role: 'status' });
        const save = () => {
            const link = h('a', { href: URL.createObjectURL(new Blob([`${secret}\n`], { type: 'text/plain' })), download: `nettrades-token-${id}.txt` });
            link.click();
            URL.revokeObjectURL(link.href);
        };
        made.replaceChildren(
            h('strong', {}, 'The new token. It is shown only now.'),
            h('code', { tabindex: 0 }, secret),
            h('div', { class: 'row' }, button('Copy', async () => {
                try {
                    await navigator.clipboard.writeText(secret);
                    copied.textContent = 'Copied.';
                } catch { copied.textContent = 'Not copied. Select the text instead.'; }
            }), button('Save as a file', save), button('Hide', () => made.replaceChildren()), copied),
            h('p', { class: 'hint' }, join
                ? 'On the other computer, open the NETTRADES Launcher, install it as a GPU worker, and paste the token there. Treat it like a password: who has it can join one computer.'
                : 'This Coordinator has no address for other computers yet, so only this computer can use the token. Set the address up with scripts/configure-hub-for-spokes.sh first.'),
            ...(pin ? [h('p', { class: 'hint' }, 'The computer shows this fingerprint when it joins. It must be the same: ', h('code', {}, pin))] : []));
    }

    async function make() {
        say('');
        const r = await call('POST', '/nodes/enrolment-tokens', { role: role.value, ttl_seconds: Number(lasts.value) });
        if (!r.ok) return say(`Not made: ${why(r)}`, true);
        show(r.data);
        return refresh();
    }

    async function revoke(token) {
        const r = await call('POST', `/nodes/enrolment-tokens/${token.id}/revoke`);
        await refresh();
        say(r.ok ? `Token ${token.id} is revoked.` : r.status === 404 ? `Token ${token.id} can't be used any more: a computer joined with it, or its time is over.` : `Not done: ${why(r)}`, !r.ok);
    }

    async function refresh() {
        const r = await call('GET', '/nodes/enrolment-tokens');
        // Auditors see the computers, but not who may join.
        box.hidden = r.status === 403;
        if (!r.ok) return list.replaceChildren(h('p', { class: 'failed' }, why(r)));
        const { tokens } = r.data;
        return list.replaceChildren(tokens.length ? h('ul', { class: 'token-list' }, tokens.map((t) => h('li', {},
            h('span', {}, h('strong', {}, `Token ${t.id}`), ` · ${(NODE_ROLES[t.role] || t.role).split(':')[0]} · until ${new Date(t.expires_at).toLocaleString()}${t.created_by_name ? ` · made by ${t.created_by_name}` : ''}`),
            button('Revoke', () => revoke(t))))) : h('p', { class: 'hint' }, 'No token waits to be used.'));
    }

    const box = h('div', { class: 'card', id: 'node-tokens' },
        h('h3', {}, '➕ Let a computer join'),
        h('p', { class: 'hint' }, 'A computer joins with a token. Each lets one computer join, once.'),
        h('div', { class: 'row token-form' }, role, h('label', {}, 'Can be used for ', lasts), button('Make a token', make, 'primary')),
        made, status, list);
    box.refresh = () => { say(''); return refresh(); };
    return box;
}
