// =============================================================================
// FILE: launcher/test-e2e/conversation-rules-stand-in.js
// PURPOSE:
//   A stand-in for src/core/routes/conversation_rules.py, for the screens'
//   tests: nobody has chosen a rule yet, and there is one hold. A rule that
//   deletes sooner than before waits, as with the Coordinator. mark is put into
//   every text that comes from elsewhere.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function conversationRulesStandIn(mark = '') {
    const asked = []; // every change: [method, path, body]
    const hold = (more) => ({
        hold_id: `hld_${'1'.repeat(26)}`, name: `Case 7 ${mark}`, reason: `A claim is expected ${mark}`, people: [`Mia ${mark}`], workspaces: [], first_day: '2026-01-05', last_day: null,
        created_by: 'Ada', created_at: '2026-12-01T10:00:00Z', ends_at: null, ended_by: null, end_reason: null, ...more,
    });
    const now = { version: 0, decided: false, grace_days: 7, rules: [], changed_by: null, changed_at: null, waits_until: null, until_then: null, workspaces: { [`wsp_${'0'.repeat(26)}`]: `Research ${mark}` }, holds: [hold()], past_holds: [hold({ name: `Case 1 ${mark}`, ends_at: '2026-11-01T10:00:00Z', ended_by: `Ada ${mark}`, end_reason: `It is settled ${mark}` })], may_change: true };
    const deletes = (rules) => rules.some((r) => r.delete_days);
    function answer(method, path, body) {
        const sent = body ? JSON.parse(body) : null;
        if (method !== 'GET') asked.push([method, path, sent]);
        if (path.endsWith('/preview')) return [{ conversations: deletes(sent.rules) ? 1234 : 0, more: false }];
        if (method === 'PUT') {
            if (sent.version !== now.version) return [{ detail: 'somebody else changed the rules. Look at them again' }, 409];
            const waits = deletes(sent.rules);
            Object.assign(now, { version: now.version + 1, until_then: waits ? now.rules : null, waits_until: waits ? '2027-01-02T10:00:00Z' : null, rules: sent.rules, decided: true, changed_by: `Ada ${mark}` });
        }
        if (method === 'POST' && path.endsWith('/holds')) {
            if (sent.name === 'wrong') return [{ detail: `there is no such person ${mark}` }, 422];
            now.holds = [hold({ hold_id: `hld_${'2'.repeat(26)}`, name: sent.name, reason: sent.reason, people: [], first_day: null }), ...now.holds];
        }
        if (path.endsWith('/end')) now.holds = now.holds.map((x) => (path.includes(x.hold_id) ? { ...x, ends_at: '2027-01-02T10:00:00Z', ended_by: 'Ada', end_reason: sent.reason } : x));
        if (path.endsWith('/go-on')) now.holds = now.holds.map((x) => (path.includes(x.hold_id) ? { ...x, ends_at: null, ended_by: null, end_reason: null } : x));
        return [now];
    }
    return { answer, asked };
};
