// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/audit-check.js
// PURPOSE:
//   Whether the record of changes is as it was written (#621), on the tab
//   Changes of the admin console: when it was checked and what was found, a
//   check now, why something isn't as it was, and the record of a period as a
//   signed file. src/core/audit_chain.py does the work.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */
/* exported auditCheck */
'use strict';

// What a check can find. The name is that of the record, block or checkpoint.
const RECORD_FINDINGS = {
    changed: 'This record was changed',
    removed: 'This record is gone',
    added: 'This record was added past the platform',
    month_removed: 'The records of this month are gone',
    block_changed: 'This block of the chain was changed',
    blocks_missing: 'These blocks of the chain are gone',
    checkpoint: 'The record isn\'t what it was at this checkpoint',
    checkpoint_unsigned: 'This checkpoint has no right signature',
};
const FINDINGS_SHOWN = 50;

/** call(method, path, body) asks the Coordinator: { ok, status, data, error }.
 *  parts: the names of the parts of the platform, by their keys. */
function auditCheck(call, parts) {
    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);
    const why = (r) => (typeof r.data?.detail === 'string' ? r.data.detail : r.error || 'the Coordinator gave no answer');
    const time = (at) => new Date(at).toLocaleString();
    const many = (n, one) => `${n.toLocaleString()} ${one}${n === 1 ? '' : 's'}`;
    const result = h('div', { role: 'status' });
    const status = h('p', { class: 'hint', role: 'status' });
    const say = (text, bad = false) => { status.textContent = text; status.className = bad ? 'hint failed' : 'hint'; };
    const reason = h('input', { type: 'text', maxlength: 1000, placeholder: 'For example: the backup of 3 May was restored', 'aria-label': 'Why the record is not as it was' });
    let waits = null;

    function show({ check, running, checkpoints_on: signs, may_explain: mayExplain }) {
        clearTimeout(waits);
        // Only while somebody looks at it.
        if (running) waits = setTimeout(() => { if (box.offsetParent) refresh(); }, 2000);
        checkNow.disabled = running;
        checkNow.textContent = running ? 'Checking…' : 'Check now';
        make.disabled = !signs;
        const findings = check?.findings || [];
        result.replaceChildren(
            h('p', {}, !check ? 'The record wasn\'t checked yet. That happens once a day.'
                : findings.length ? h('strong', { class: 'failed' }, `⚠ The record isn't as it was written: ${many(findings.length, 'difference')}.`)
                    : h('strong', {}, '✓ The record is as it was written.')),
            ...(check ? [h('p', { class: 'hint' }, `Checked ${time(check.finished_at)}: ${many(check.blocks, 'block')}, ${many(check.records, 'record')}, ${many(check.checkpoints, 'signed checkpoint')}.`)] : []),
            ...(signs ? [] : [h('p', { class: 'failed' }, 'The record isn\'t signed and can\'t be exported, because this Coordinator has no OpenBao. scripts/init-openbao.sh sets it up.')]),
            ...(findings.length ? [
                h('ul', {}, findings.slice(0, FINDINGS_SHOWN).map((f) => h('li', {}, `${RECORD_FINDINGS[f.what] || f.what}: `, h('code', {}, f.name)))),
                ...(findings.length > FINDINGS_SHOWN ? [h('p', { class: 'hint' }, `And ${findings.length - FINDINGS_SHOWN} more.`)] : []),
                ...(mayExplain ? [
                    h('p', { class: 'hint' }, 'A restored backup is older than the last checkpoints, so it is reported here. When you know the reason, write it down. It becomes part of the record. If you don\'t know it, find out who had access to the database first.'),
                    h('div', { class: 'row token-form' }, reason, button('Explain', explain)),
                ] : [h('p', { class: 'hint' }, 'An administrator can explain this.')]),
            ] : []));
    }

    async function tell(asked, done = '') {
        const r = await asked;
        if (!r.ok) say(`Not done: ${why(r)}`, true);
        else {
            say(done);
            show(r.data);
        }
        return r.ok;
    }

    async function explain() {
        if (reason.value.trim().length < 5) { say('Write down why, please.', true); return; }
        const done = await tell(call('POST', '/audit/explain', { reason: reason.value.trim() }), 'Explained. The reason is in the record.');
        if (done) reason.value = '';
    }
    const checkNow = button('Check now', () => tell(call('POST', '/audit/check')));

    // The record of a period. The days are those of this computer's clock.
    const day = (offset) => { const d = new Date(); d.setDate(d.getDate() + offset); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, '0')).join('-'); };
    const from = h('input', { type: 'date', value: day(-30) });
    const to = h('input', { type: 'date', value: day(0) });
    const part = h('select', { 'aria-label': 'Which part' }, h('option', { value: '' }, 'Everything'),
        Object.entries(parts).sort((a, b) => a[1].localeCompare(b[1])).map(([value, name]) => h('option', { value }, name)));
    const make = button('Export', async () => {
        const [since, until] = [new Date(`${from.value}T00:00`), new Date(`${to.value}T00:00`)];
        until.setDate(until.getDate() + 1); // the last day belongs to it
        if (Number.isNaN(Number(since)) || Number.isNaN(Number(until)) || since >= until) return say('Choose the first and the last day.', true);
        const query = new URLSearchParams({ since: since.toISOString(), until: until.toISOString() });
        if (part.value) query.set('domain', part.value);
        make.disabled = true;
        say('Making the file…');
        try {
            const r = await fetch(`/admin/api/audit/export?${query}`);
            if (!r.ok) {
                const said = await r.json().catch(() => ({}));
                return say(`Not exported: ${typeof said.detail === 'string' ? said.detail : `HTTP ${r.status}`}`, true);
            }
            const file = await r.blob();
            // Its last line is the signature. Without it, the file broke off.
            if (!(await file.slice(-2000).text()).trimEnd().split('\n').at(-1).includes('"signature"')) return say('Not exported: the file broke off. Try again.', true);
            const link = h('a', { href: URL.createObjectURL(file), download: `nettrades-changes-${from.value}-${to.value}.jsonl` });
            link.click();
            URL.revokeObjectURL(link.href);
            return say('Exported. That it was exported is in the record too.');
        } catch { return say('Not exported: the connection broke off.', true); } finally { make.disabled = false; }
    });

    async function refresh() {
        const r = await call('GET', '/audit/check');
        if (r.ok) show(r.data);
        else result.replaceChildren(h('p', { class: 'failed' }, why(r)));
    }

    const box = h('div', { class: 'card', id: 'audit-check' },
        h('h3', {}, '🔏 Is this record complete?'),
        h('p', { class: 'hint' }, 'Each record has a checksum that depends on all records before it, and once an hour the last one is signed. So a record that was changed or removed is found.'),
        result, h('div', { class: 'row' }, checkNow),
        h('h4', {}, 'Hand it over'),
        h('p', { class: 'hint' }, 'A signed file that others can check without this Coordinator, with scripts/check-audit-export.py. It says who changed what, so give it only to those who may know.'),
        h('div', { class: 'row token-form' }, h('label', {}, 'From ', from), h('label', {}, 'to ', to), part, make),
        status);
    box.refresh = () => { say(''); return refresh(); };
    return box;
}
