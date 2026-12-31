// =============================================================================
// FILE: launcher/page/connect.js
// PURPOSE:
//   Connect apps: other programs can use the models of this computer. A
//   program asks for an address, a key and the name of a model. Below that,
//   which formats this computer answers in (#184, policy-view.js).
//
//   Keys (#178): each program gets its own. It can chat and list the models,
//   and look into the allowed folders (#645) only when that is ticked; it can
//   be revoked. A new key is shown once and not kept here.
//
//   Somebody who is signed in to their organisation makes keys for its models
//   too (#369): the panel of the web page /keys (KeysAdmin.mine). Below it are
//   their own access to business systems and the changes that were proposed to
//   them there (#293), when there are any.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, views, head, action, ask, reason, copyButton, timeAgo, askFirst, showToast, switchTab, modelStore, PolicyView, KeysAdmin, ConnectionsAdmin, MyChanges, callCoordinator */

const connectCard = (id, title, about, ...inside) => h('section', { class: 'card', id, 'aria-label': title }, h('h3', {}, title), h('p', { class: 'muted' }, about), inside);

/** Something that a program asks for, and a button that copies it. */
const connectLine = (what, value, missing = '') => {
    const copy = copyButton(value, { 'aria-label': `Copy: ${what}` });
    copy.disabled = !value;
    return h('div', { class: 'connect-line' }, h('span', { class: 'connect-what' }, what), h('code', { class: 'connect-value' }, value || missing), copy);
};

views.connect = () => h('div', { class: 'stack connect' },
    head('Connect apps', 'A program that works with ChatGPT or Claude can use the models on this computer instead: a code editor, a notes program or your own script. Nothing is sent to OpenAI or Anthropic. It asks for three things.'),
    addressCard(), keysCard(), namesCard(), formatsCard(), organisationCard());

function addressCard() {
    const lines = h('div', {});
    ask('nodeStatus').then(({ address }) => {
        const no = 'The program that answers is not running.';
        fill(lines, connectLine('For the OpenAI format', address && `http://${address}/v1`, no), connectLine('For the Anthropic format', address && `http://${address}`, no));
    });
    return connectCard('node-address-section', '1. Address', 'Often called "base URL". Only programs on this computer can reach it.', lines);
}

function namesCard() {
    const list = h('div', {});
    const card = connectCard('node-names-section', '3. Model', 'The name that a program asks for. A model starts by itself when a program uses it.', list);
    let shown = null;
    const draw = () => {
        const models = modelStore.state.models || [];
        const now = JSON.stringify(models.map((m) => [m.id, m.name]));
        if (now === shown) return;
        shown = now;
        fill(list, ...(models.length ? models.map((m) => connectLine(m.name, m.id))
            : [h('p', {}, 'There is no model on this computer yet.'), action('Get a model', () => switchTab('models'))]));
    };
    const off = modelStore.watch(() => { if (card.isConnected) draw(); else if (card.dataset.shown) off(); });
    queueMicrotask(() => { card.dataset.shown = 'yes'; modelStore.refreshModels(); });
    draw();
    return card;
}

// ─── The organisation's models ───────────────────────────────────────────────

function organisationCard() {
    const inside = h('div', { id: 'my-keys' }, 'Looking…');
    const title = 'Models of your organisation';
    const card = connectCard('my-keys-section', title, 'Bigger models than this computer can run, and the same ones for everybody. A program needs another address and another key for them.', inside);
    ask('signInState').then((s) => {
        if (!s.success) { fill(inside, h('p', { class: 'bad-text' }, `This can't be shown: ${reason(s)}`)); return; }
        if (!s.person) {
            fill(inside, h('div', { class: 'buttons' }, h('span', {}, 'You need to be signed in to your organisation for it.'), action('Sign in', () => switchTab('settings'), '', { id: 'my-keys-sign-in' })));
            return;
        }
        const panels = [...[KeysAdmin, ConnectionsAdmin].map((x) => x.mine({ call: callCoordinator })), MyChanges.panel({ call: callCoordinator })];
        fill(inside, h('p', {}, `You are signed in to ${s.organisation} as ${s.person.name}.`), ...panels);
        for (const panel of panels) panel.refresh();
    });
    return card;
}

// ─── Keys ────────────────────────────────────────────────────────────────────

// The last one is only for programs that need it: see Settings, Privacy (#645).
const SCOPES = { inference: 'Chat', 'models:read': 'List the models', agents: 'Look into the folders you allowed' };

function keysCard() {
    const list = h('div', { id: 'node-keys-list' }, 'Looking…');
    const fresh = h('div', { class: 'once', id: 'node-key-shown', hidden: '' });
    const name = h('input', { type: 'text', id: 'node-key-name', maxlength: '64', placeholder: 'Name, for example "Code editor"', 'aria-label': 'Name of the key' });
    const ticks = Object.entries(SCOPES).map(([value, text]) => h('label', {}, h('input', { type: 'checkbox', class: 'node-key-scope', value, ...(value !== 'agents' && { checked: '' }) }), text));
    const ends = h('select', { id: 'node-key-expiry', 'aria-label': 'How long the key works' },
        [[30, 'Works for 30 days'], [90, 'Works for 90 days'], [365, 'Works for a year'], [0, 'Works until you revoke it']].map(([days, text]) => h('option', { value: String(days) }, text)));
    ends.value = '90';
    const create = action('Create key', async () => {
        const scopes = ticks.map((t) => t.firstChild).filter((b) => b.checked).map((b) => b.value);
        const r = await ask('nodeKeyCreate', { name: name.value, scopes, expiresInDays: Number(ends.value) });
        if (!r.success || !r.data || typeof r.data.key !== 'string') { showToast(`Not created: ${reason(r)}`, 'error', 9000); return; }
        name.value = '';
        // The NODE keeps only its hash, and this page forgets it with "Done".
        fill(fresh, h('strong', {}, 'Copy this key now. It is not shown again.'), h('code', {}, r.data.key),
            h('div', { class: 'buttons' }, copyButton(r.data.key), action('Done', () => { fill(fresh); fresh.hidden = true; })));
        fresh.hidden = false;
        await draw();
    }, 'btn-primary');
    const day = (t) => new Date(t).toLocaleDateString();

    async function draw() {
        const r = await ask('nodeKeysList');
        const keys = r.success && r.data && Array.isArray(r.data.keys) ? r.data.keys : null;
        if (!keys) { fill(list, h('p', { class: 'bad-text' }, `The keys can't be shown: ${reason(r)}`)); return; }
        if (!keys.length) { fill(list, h('p', { class: 'muted' }, 'No keys yet.')); return; }
        fill(list, h('div', { class: 'rows' }, keys.map((k) => h('div', { class: 'row' },
            h('div', { class: 'row-what' }, h('strong', {}, k.name), ' ', h('code', {}, `…${k.last4}`),
                h('p', {}, [(k.scopes || []).map((s) => SCOPES[s] || s).join(', '), `used ${timeAgo(k.last_used)}`, k.expires_at ? `works until ${day(k.expires_at)}` : 'works until you revoke it'].join(' · '))),
            action('Revoke', async () => {
                if (!await askFirst(`Revoke the key "${k.name}"?`, 'Programs that use it stop working at once.', 'Revoke', 'btn-danger')) return;
                const gone = await ask('nodeKeyRevoke', String(k.id));
                if (!gone.success) showToast(`Not revoked: ${reason(gone)}`, 'error');
                await draw();
            }, 'btn-danger', { 'aria-label': `Revoke ${k.name}` })))));
    }
    draw();
    return connectCard('node-keys-section', '2. Key', 'Often called "API key". Give each program its own. It can do what you tick here and nothing else, and you can revoke it at any time.',
        h('div', { class: 'connect-form' }, name, ticks, ends, create), fresh, h('div', { class: 'section' }, h('h3', {}, 'Your keys'), list));
}

// ─── Formats ─────────────────────────────────────────────────────────────────

function formatsCard() {
    const list = h('div', { id: 'node-policy-body' }, 'Looking…');
    async function draw() {
        const v = PolicyView.policyView(await ask('nodePolicyGet'));
        if (!v.ok) { fill(list, h('p', { class: 'bad-text' }, `They can't be shown: ${v.error}`)); return; }
        const boxes = {};
        fill(list, ...v.formats.map((f) => {
            const box = boxes[f.key] = h('input', { type: 'checkbox', class: 'switch', change: async () => {
                const body = PolicyView.formatsBody(v, Object.fromEntries(Object.entries(boxes).map(([key, b]) => [key, b.checked])));
                const r = body ? await ask('nodePolicySet', body) : { error: 'those settings are not valid' };
                if (!r.success) showToast(`Not saved: ${reason(r)}`, 'error', 10000);
                await draw();
            } });
            box.checked = f.on;
            box.disabled = f.locked;
            return h('label', { class: 'check connect-line' }, box, h('span', {}, f.label), f.note && h('span', { class: 'muted' }, f.note));
        }));
    }
    draw();
    return connectCard('node-policy-section', 'Formats', 'The formats that this computer answers in. Most people leave them all on.', list);
}
