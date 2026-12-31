// =============================================================================
// FILE: launcher/connected-changes.js
// PURPOSE:
//   A change in a system of the organisation that the model on this computer
//   proposes (#293): it is shown to the person, and made only after their yes.
//
//     1. The Coordinator asks the system what the change would do: which
//        record, and each field before and after. Nothing is changed yet.
//     2. The page shows exactly that (page/questions.js), and not what the
//        model says about it.
//     3. After the yes the Coordinator makes the change it has kept. Nothing
//        that is sent from here could make it another one.
//
//   No answer is a no. When the answer of the last step gets lost, the
//   Coordinator is asked how the change ended; if nobody knows, that is what
//   the person and the model are told, and nothing is sent again.
//
//   It has no Electron imports; connected-tools.js uses it.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const coordinatorApi = require('./coordinator-api');

const PATH = '/connected-changes';
const ID = /^chg_[0-9A-Z]{26}$/;
// Longer than the Coordinator and the gateway wait for a system together.
const LOOK_MS = 160_000;
const MAKE_MS = 170_000;

const text = (v, most) => String(v === null || v === undefined ? '' : v).slice(0, most);

/** What the page shows, or null when it isn't a change that could be shown whole. */
function questionOf(change) {
    const c = change && typeof change === 'object' ? change : {};
    if (!ID.test(c.change_id) || !Array.isArray(c.fields) || !c.fields.length || Number.isNaN(Date.parse(c.until))) return null;
    const plain = (v) => v === null || ['string', 'number', 'boolean'].includes(typeof v);
    if (!c.fields.every((f) => f && typeof f.name === 'string' && plain(f.old) && plain(f.new))) return null;
    return {
        kind: 'change', until: c.until, title: text(c.title, 200), system: text(c.system, 200), address: text(c.address, 300),
        record: c.record ? { id: text(c.record.id, 40), name: text(c.record.name, 300) } : null,
        fields: c.fields.map((f) => ({ name: f.name, old: f.old, new: f.new })),
    };
}

/** How a change ended: { state, said, record_id }. The state is "unknown" when nobody can say. */
async function make(deps, id) {
    const r = await coordinatorApi.call({ ...deps, waitMs: MAKE_MS }, 'POST', `${PATH}/${id}/approve`);
    if (r.ok) return r.data;
    const list = await coordinatorApi.call(deps, 'GET', PATH);
    const now = list.ok && Array.isArray(list.data.changes) ? list.data.changes.find((c) => c.change_id === id) : null;
    if (now && ['done', 'failed', 'refused', 'unknown'].includes(now.state)) return now;
    if (now && now.state !== 'doing') {
        await coordinatorApi.call(deps, 'POST', `${PATH}/${id}/refuse`); // so that it can't be made later
        return { state: 'failed', said: r.error };
    }
    return { state: 'unknown', said: 'the Coordinator didn\'t say whether it was made. Look in the system before you try it again' };
}

const sentence = (s) => text(s, 500).replace(/([^.!?])$/, '$1.');

/**
 * One change: { output, step }, or null when the person pressed Stop before it
 * was made. output is for the model.
 *   askPerson(question, signal)  a promise of true, or of false for a no, no
 *                                answer, or Stop
 */
async function change(deps, tool, given, { askPerson, signal }) {
    const step = { organisation: true, change: true, tool: text(tool.title || tool.name, 200), systems: [], ok: false };
    const no = (why, more = '') => ({ output: `Error: ${sentence(why)} Nothing was changed.${more} Tell the person.`, step: { ...step, why } });
    const asked = await coordinatorApi.call({ ...deps, waitMs: LOOK_MS }, 'POST', PATH, { tool: tool.name, arguments: given });
    if (!asked.ok) return signal.aborted ? null : no(asked.error);
    const question = questionOf(asked.data);
    const id = asked.data && asked.data.change_id;
    if (!question) return no('the Coordinator sent something else than a change');
    step.systems = [question.system];
    const yes = !signal.aborted && await askPerson(question, signal);
    if (!yes || signal.aborted) {
        await coordinatorApi.call(deps, 'POST', `${PATH}/${id}/refuse`);
        if (signal.aborted) return null;
        return { output: 'The person did not allow this change. Nothing was changed. Do not propose it again unless they ask for it.', step: { ...step, why: 'you didn\'t allow it, so nothing was changed' } };
    }
    // From here on Stop doesn't take it back, so the end is always told.
    const end = await make(deps, id);
    if (end.state === 'done') {
        const record = question.record ? question.record.name : text((question.fields.find((f) => f.name === 'name') || {}).new, 300);
        return { output: `Done. It was changed in ${question.system}: record ${text(end.record_id, 40)}.`, step: { ...step, ok: true, record } };
    }
    if (end.state === 'unknown') return { output: `Nobody knows whether the change was made: ${sentence(end.said)} Do not try it again. Tell the person to look in ${question.system}.`, step: { ...step, unknown: true, why: text(end.said, 500) } };
    return no(end.said || 'the change was not made');
}

module.exports = { change, questionOf };
