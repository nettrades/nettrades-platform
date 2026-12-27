// =============================================================================
// FILE: launcher/page/tokens.js
// PURPOSE:
//   Letting a computer join the Coordinator: enrolment tokens (#337). Each
//   works once, for one computer, until it expires. The main process makes
//   every call with the service key (enrolment-tokens.js); this page never
//   sees the key.
//
//   A new token is shown once. "Save to a file" names it by its id, so the
//   token is never sent back from here, and closing its window forgets it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, views, head, chip, action, problem, empty, ask, reason, askFirst, copyButton, showToast, openDialog, webInstead */

const TOKEN_ROLES = { rpc_worker: 'GPU worker', inference_server: 'Inference NODE' };
const TOKEN_STATES = { open: ['Open', 'good'], used: ['Used', 'info'], expired: ['Expired', 'warn'], revoked: ['Revoked', 'bad'] };
let closedTokens = false; // also those that can't be used any more

views.tokens = function () {
    const list = h('div', { id: 'tokens-content' }, h('p', { class: 'muted' }, 'Looking…'));
    const when = (iso) => { const d = new Date(iso || NaN); return Number.isNaN(d.getTime()) ? '' : d.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }); };
    const became = (t) => (t.state === 'used' ? `used by ${t.used_by_node_key || 'a computer'}` : t.state === 'revoked' ? `revoked by ${t.revoked_by || 'somebody'}` : `works until ${when(t.expires_at)}`);

    async function draw() {
        const r = await ask('listTokens', { includeClosed: closedTokens });
        if (!r.success) { fill(list, problem('The tokens can’t be shown', reason(r), draw), webInstead()); return; }
        const tokens = r.tokens || [];
        fill(list, tokens.length ? h('div', { class: 'rows' }, tokens.map((t) => h('div', { class: 'row token-row' },
            h('div', { class: 'row-what' }, h('strong', {}, TOKEN_ROLES[t.role] || t.role), h('p', {}, `Made by ${t.created_by || 'somebody'}, ${when(t.created_at)} · ${became(t)}`)),
            chip(...(TOKEN_STATES[t.state] || ['Unknown', ''])),
            t.state === 'open' && action('Revoke', () => revoke(t.id), 'btn-danger btn-revoke-token'))))
            : empty('plug', closedTokens ? 'No tokens yet' : 'No open tokens', 'Make one for the computer that should join.'));
    }

    async function revoke(id) {
        if (!await askFirst('Revoke this token?', 'A computer that has not joined yet can no longer use it.', 'Revoke', 'btn-danger')) return;
        const r = await ask('revokeToken', id);
        if (!r.success) showToast(`Not revoked: ${reason(r)}`, 'error', 9000);
        await draw();
    }

    function make() {
        let id = null;
        const role = h('select', { id: 'token-role' }, Object.entries(TOKEN_ROLES).map(([value, name]) => h('option', { value }, name)));
        const ttl = h('select', { id: 'token-ttl' }, [[3600, 'One hour'], [86400, 'A day'], [604800, 'A week']].map(([s, name]) => h('option', { value: String(s) }, name)));
        ttl.value = '86400';
        const result = h('div', { role: 'status' });
        const go = h('button', { type: 'button', class: 'btn btn-primary', id: 'btn-token-submit', click: async () => {
            go.disabled = true;
            const r = await ask('createToken', { role: role.value, ttlSeconds: Number(ttl.value) });
            if (!r.success || !r.token) {
                go.disabled = false;
                fill(result, h('p', { class: 'bad-text' }, `Not made: ${reason(r)}`));
                return;
            }
            // The window may have been closed meanwhile: then nobody saw it.
            if (!result.isConnected) { ask('forgetEnrolmentToken', r.id); return; }
            // One for each window, so a second can't replace it before it is saved.
            go.hidden = true;
            ({ id } = r);
            fill(result, h('div', { class: 'once' }, h('strong', {}, 'Copy it or save it now. It is not shown again.'), h('code', { id: 'token-plaintext' }, r.token),
                h('div', { class: 'buttons' }, copyButton(r.token), action('Save to a file', async () => {
                    const saved = await ask('saveEnrolmentToken', id);
                    if (saved.success) showToast('Saved to a file that only you can read', 'success');
                    else if (!saved.canceled) showToast(`Not saved: ${reason(saved)}`, 'error', 9000);
                }, '', { id: 'btn-save-token' }))),
            r.kind === 'join' ? r.ca_pin && h('p', { class: 'muted token-pin' }, 'The other computer shows a fingerprint when it joins. It has to be this one: ', h('code', {}, r.ca_pin))
                : h('p', { class: 'note warn' }, 'This Coordinator has no address for other computers yet, so the token works only on this one. Set up its NODE address first.'),
            h('p', { class: 'muted' }, 'On the other computer: open the Launcher, Library, "GPU worker", and paste the token. Without the Launcher: save it in a file and run'),
            h('pre', {}, 'sudo bash scripts/install-node.sh --coordinator=ADDRESS --token-file=FILE'));
            draw();
        } }, 'Make the token');
        const field = (text, control) => h('div', { class: 'connect-line' }, h('label', { class: 'connect-what', for: control.id }, text), control);
        openDialog([h('h2', {}, 'Add a computer'), h('p', { class: 'muted' }, 'The computer that joins shows a token once.'), field('What it does', role), field('The token works for', ttl), result,
            h('div', { class: 'buttons' }, go, action('Close', closeDialog))],
        { label: 'Add a computer', closed: () => { fill(result); if (id !== null) ask('forgetEnrolmentToken', id); } });
    }

    const older = h('input', { type: 'checkbox', id: 'tokens-show-closed', change: () => { closedTokens = older.checked; draw(); } });
    older.checked = closedTokens;
    draw();
    return h('div', { class: 'stack' }, head('Add a computer', 'A computer joins with a token. Each token works once, for one computer.', action('Refresh', draw), action('Make a token', make, 'btn-primary', { id: 'btn-create-token' })),
        h('label', { class: 'check' }, older, 'Also show used, expired and revoked tokens'), list);
};
