// =============================================================================
// FILE: launcher/conversations-admin.js
// PURPOSE:
//   How long people's conversations are kept, who may delete them, and holds
//   (#622, src/core/routes/conversation_rules.py). In the Launcher under
//   Organisation and in the Coordinator's admin console; the image of the web
//   pages holds a copy of this file, conversations-admin.css and dom.js.
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. The Coordinator decides what is allowed, and what
//   the rules mean. Nothing here shows what somebody wrote.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const PATH = '/conversation-rules';
    const TIMES = [[30, '30 days'], [90, '90 days'], [183, '6 months'], [365, '1 year'], [731, '2 years'], [1096, '3 years'], [2192, '6 years'], [2557, '7 years'], [3653, '10 years']];
    const PEOPLE = {
        yes: 'Yes. What they delete is removed',
        list: 'Only from their own list. The organisation keeps it',
        no: 'No',
    };

    /** Why it was not done, for a person. */
    function failure(r) {
        const why = (r.data && r.data.detail) || r.error;
        if (typeof why === 'string') return why;
        return Array.isArray(why) && why[0] ? why[0].msg : 'the Coordinator gave no answer';
    }

    const day = (at) => new Date(at).toLocaleDateString([], { dateStyle: 'long' });
    /** A number of days as people say it. */
    const length = (days) => (TIMES.find(([n]) => n === days) || [0, `${days} ${days === 1 ? 'day' : 'days'}`])[1];
    /** The day itself, whatever the time zone is. */
    const date = (text) => new Date(`${text}T00:00`).toLocaleDateString([], { dateStyle: 'medium' });

    /** For which conversations a rule is. */
    function whose(rule, names) {
        const kind = { models: 'with AI models', agents: 'with agents' }[rule.kind];
        const where = rule.workspace_id && `Workspace “${names[rule.workspace_id] || rule.workspace_id}”`;
        if (!where && !kind) return 'The whole organisation';
        return [where || 'Everywhere', kind && `conversations ${kind}`].filter(Boolean).join(', ');
    }

    /** What a rule says, in sentences. */
    function told(rule) {
        const { keep_days: keep, delete_days: remove, people_delete: people, unrecorded } = rule;
        return [
            keep !== null && (keep ? `Kept for at least ${length(keep)}.` : 'No time that they have to be kept.'),
            remove !== null && (remove ? `Deleted ${length(remove)} after the last message.` : 'Never deleted by themselves.'),
            people !== null && { yes: 'People may delete theirs.', list: 'People may take theirs off their list; the organisation keeps them.', no: 'People can\'t delete theirs.' }[people],
            typeof unrecorded === 'boolean' && (unrecorded ? 'People may chat without a record.' : 'No chats without a record.'),
        ].filter(Boolean).join(' ');
    }

    /** What a hold covers. */
    function covers(hold) {
        const { people, workspaces, first_day: first, last_day: last } = hold;
        const time = first && last ? `from ${date(first)} to ${date(last)}` : first ? `from ${date(first)} on` : last ? `up to ${date(last)}` : '';
        const parts = [people.length && `of ${people.join(', ')}`, workspaces.length && `in ${workspaces.join(', ')}`, time].filter(Boolean);
        return parts.length ? `Conversations ${parts.join(', ')}` : 'All conversations';
    }

    // A NODE doesn't know who uses it (#644).
    const NOT_ON_NODES = 'A hold of some people or workspaces doesn\'t cover chats that they saved on their own computers with a NODE. A hold of everything, or of some days, does: then no NODE removes a chat.';

    /** How many conversations a change deletes. */
    function many(n, more) {
        if (!n) return 'more conversations than can be counted here that are';
        return `${more ? 'more than ' : ''}${n.toLocaleString()} ${n === 1 ? 'conversation that is' : 'conversations that are'}`;
    }

    const same = (a, b) => a.workspace_id === b.workspace_id && a.kind === b.kind;

    /** Whether somebody has to choose yet. */
    const undecided = (data) => !data.decided;
    const REMINDER = 'Nobody has chosen yet how long conversations are kept. Until then all of them are kept, and people can delete their own.';

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);
    const submit = (text, look = 'primary') => h('button', { type: 'submit', class: `btn btn-${look}` }, text);
    const field = (label, input, hint) => h('label', { class: 'conversations-field' }, h('span', {}, label), input, hint && h('small', {}, hint));

    /** A choice of a time: some that are usual, or any number of days. value() gives days, or null. */
    function time(name, days, none) {
        const known = days === null ? '' : none.has(days) || TIMES.some(([n]) => n === days) ? String(days) : 'other';
        const choices = [...[...none].map(([n, text]) => [n === null ? '' : String(n), text]), ...TIMES.map(([n, text]) => [String(n), text]), ['other', 'Another number of days']];
        const select = h('select', { name }, choices.map(([value, text]) => h('option', { value, selected: value === known }, text)));
        const other = h('input', { type: 'number', name: `${name}_days`, min: 1, max: 36500, 'aria-label': 'Days', value: known === 'other' ? days : '' });
        const show = () => { other.hidden = select.value !== 'other'; other.required = !other.hidden; };
        select.addEventListener('change', show);
        show();
        return { el: h('div', { class: 'conversations-time' }, select, other), value: () => (select.value === 'other' ? Number(other.value) : select.value === '' ? null : Number(select.value)) };
    }

    /** Finds people or workspaces while their name is typed. chosen is a Map of IDs and names. */
    function finder(call, what, chosen, changed = () => {}) {
        const people = what === 'people';
        const label = people ? 'Find a person: name or e-mail address' : 'Find a workspace';
        const boxes = h('div', { class: 'conversations-ticks' });
        let latest = 0;
        const look = async () => {
            const mine = ++latest;
            const q = encodeURIComponent(input.value.trim());
            const r = await call('GET', people ? `/identity/people?limit=20&q=${q}` : `/workspaces?q=${q}`);
            if (mine !== latest) return; // something else was typed meanwhile
            if (!r.ok) { boxes.replaceChildren(h('p', { class: 'failed' }, failure(r))); return; }
            const found = (people ? r.data.people.map((p) => [p.principal_id, p.email && p.email !== p.name ? `${p.name} (${p.email})` : p.name])
                : r.data.workspaces.map((w) => [w.workspace_id, w.name])).filter(([id]) => !chosen.has(id));
            boxes.replaceChildren(...[...chosen, ...found].map(([id, name]) => h('label', {},
                h('input', { type: 'checkbox', checked: chosen.has(id), change: (e) => { if (e.target.checked) chosen.set(id, name); else chosen.delete(id); changed(); } }), ` ${name}`)));
            if (!boxes.children.length) boxes.append(h('small', {}, 'Nothing was found.'));
        };
        const input = h('input', { type: 'search', placeholder: label, 'aria-label': label, input: look });
        return { el: h('div', {}, input, boxes), look };
    }

    function panel({ call }) {
        const status = h('p', { class: 'conversations-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `conversations-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const inside = h('div', { class: 'conversations-inside' });
        let data = null;

        /** Sends something, and shows how it is then. Returns why it was not done. */
        async function send(method, path, body, done) {
            const r = await call(method, `${PATH}${path}`, body);
            if (!r.ok) {
                const why = `Not done: ${failure(r)}`;
                if (r.status === 409) await refresh();
                say(why, true);
                return why;
            }
            draw(r.data);
            say(done || (data.waits_until ? `Saved. More conversations are deleted from ${day(data.waits_until)} on. Until then you can take it back.` : 'Saved. It counts from now on.'));
            return '';
        }

        const save = (rules, done) => send('PUT', '', { version: data.version, rules }, done);

        /** Asks first when a set of rules would delete more than now. where: the place of the question. */
        async function propose(rules, where, back) {
            say('Counting what this deletes…');
            const r = await call('POST', `${PATH}/preview`, { rules });
            if (!r.ok) { say(`Not done: ${failure(r)}`, true); return; }
            const { conversations: n, more } = r.data;
            if (!n && !more) { await save(rules); return; }
            say('');
            const question = h('div', { class: 'conversations-question', role: 'group', tabindex: '-1' },
                h('p', {}, h('strong', {}, `This deletes ${many(n, more)} kept now.`),
                    ` It begins in ${data.grace_days} days, and you can take it back until then. What was deleted can't be brought back. What a hold covers stays.`),
                h('div', { class: 'conversations-buttons' }, button('Go back', back), button('Save, and delete them then', () => save(rules), 'danger')));
            where.replaceChildren(question);
            question.focus();
        }

        // ─── The rules ───
        function ruleForm(rule, isNew, cancel) {
            const whole = !isNew && !rule.workspace_id && !rule.kind;
            const inherits = whole ? [] : [[null, 'As the other rules say']];
            const keep = time('keep', whole ? rule.keep_days || 0 : rule.keep_days, new Map([...inherits, [0, 'No time']]));
            const remove = time('remove', whole ? rule.delete_days || 0 : rule.delete_days, new Map([...inherits, [0, 'Never']]));
            const people = h('select', { name: 'people' }, !whole && h('option', { value: '' }, 'As the other rules say'),
                Object.entries(PEOPLE).map(([value, text]) => h('option', { value, selected: value === (rule.people_delete || (whole ? 'yes' : '')) }, text)));
            const without = h('select', { name: 'unrecorded' }, !whole && h('option', { value: '' }, 'As the other rules say'),
                [['no', 'No'], ['yes', 'Yes']].map(([value, text]) => h('option', { value, selected: value === (rule.unrecorded === null ? (whole ? 'no' : '') : rule.unrecorded ? 'yes' : 'no') }, text)));
            const kind = h('select', { name: 'kind' }, h('option', { value: '' }, 'All conversations'), h('option', { value: 'models' }, 'With AI models'), h('option', { value: 'agents' }, 'With agents'));
            const chosen = new Map();
            const where = finder(call, 'workspaces', chosen);
            const scope = h('select', { name: 'scope', change: () => { where.el.hidden = !scope.value; if (scope.value) where.look(); } },
                h('option', { value: '' }, 'Everywhere'), h('option', { value: 'some' }, 'Only in these workspaces'));
            where.el.hidden = true;
            const said = h('p', { class: 'conversations-status failed', role: 'status' });
            const place = h('div', {});
            const form = h('form', {
                class: 'conversations-form', async submit(e) {
                    e.preventDefault();
                    said.textContent = '';
                    const says = { keep_days: keep.value(), delete_days: remove.value(), people_delete: people.value || null, unrecorded: without.value ? without.value === 'yes' : null };
                    if (says.keep_days && says.delete_days && says.delete_days < says.keep_days) { said.textContent = 'They can\'t be deleted before the time that they are kept.'; return; }
                    if (scope.value && !chosen.size) { said.textContent = 'Choose at least one workspace.'; return; }
                    const places = !isNew ? [rule] : (scope.value ? [...chosen.keys()] : [null]).map((id) => ({ workspace_id: id, kind: kind.value || null }));
                    if (isNew && places.some((p) => !p.workspace_id && !p.kind)) { said.textContent = 'Say for which workspaces or which kind of conversation. The rule for the whole organisation is there already.'; return; }
                    if (isNew && Object.values(says).every((v) => v === null)) { said.textContent = 'Choose what is different.'; return; }
                    const made = places.map((p) => ({ workspace_id: p.workspace_id, kind: p.kind, ...says }));
                    await propose([...data.rules.filter((r) => !made.some((m) => same(m, r))), ...made], place, () => place.replaceChildren(form));
                },
            },
            isNew && field('Where', scope), isNew && where.el, isNew && field('Which conversations', kind),
            field('Keep them for at least', keep.el, 'Counted from the last message. It comes before everything else here: also what a person deletes is kept so long.'),
            field('Delete them after', remove.el, 'By themselves, counted from the last message.'),
            field('May people delete their own conversations?', people),
            field('May people chat without a record?', without, 'Nobody can read or find such a chat later, and no rule or hold covers it. That somebody asked is still recorded.'),
            h('div', { class: 'conversations-buttons' }, submit('Save'), button('Cancel', cancel)), said);
            place.append(form);
            return place;
        }

        function ruleRow(rule, isSet) {
            const el = h('li', {});
            const whole = !rule.workspace_id && !rule.kind;
            const show = (more) => el.replaceChildren(h('div', { class: 'conversations-row' },
                h('span', {}, h('strong', {}, whose(rule, data.workspaces)), h('small', {}, isSet ? told(rule) : 'Not chosen yet.')),
                data.may_change && h('span', { class: 'conversations-buttons' },
                    button(isSet ? 'Change' : 'Choose', () => open(ruleForm(rule, false, back)), isSet ? 'secondary' : 'primary'),
                    !whole && button('Remove', async () => {
                        const place = h('div', {});
                        show(place);
                        await propose(data.rules.filter((r) => !same(r, rule)), place, back);
                    }))), more || '');
            const back = () => { show(); el.querySelector('button').focus(); };
            const open = (form) => { show(form); form.querySelector('select, input').focus(); };
            show();
            return el;
        }

        function rulesPart() {
            const everyone = { workspace_id: null, kind: null, keep_days: null, delete_days: null, people_delete: null, unrecorded: null };
            const whole = data.rules.find((r) => same(r, everyone));
            const making = h('div', {});
            const offer = () => making.replaceChildren(button('Add an exception', () => {
                making.replaceChildren(ruleForm(everyone, true, () => { offer(); making.querySelector('button').focus(); }));
                making.querySelector('select').focus();
            }));
            if (data.may_change) offer();
            return h('section', {},
                h('h4', {}, 'How long they are kept'),
                h('ul', { class: 'conversations-list' }, ruleRow(whole || everyone, Boolean(whole)), data.rules.filter((r) => r !== whole).map((r) => ruleRow(r, true))),
                data.rules.length > 1 && h('p', { class: 'conversations-hint' }, 'The narrower rule counts, but the longest time that they have to be kept always does.'),
                h('p', { class: 'conversations-hint' }, 'The rules for the whole organisation, and those for conversations with AI models, also count for the chats that people save on their own computers with a NODE. A NODE doesn\'t know workspaces, so exceptions for them don\'t count there.'),
                making);
        }

        // ─── Holds ───
        function holdForm(cancel) {
            const name = h('input', { type: 'text', name: 'name', required: true, maxlength: 200 });
            const reason = h('textarea', { name: 'reason', required: true, maxlength: 2000, rows: 2 });
            const people = new Map();
            const workspaces = new Map();
            const who = finder(call, 'people', people);
            const where = finder(call, 'workspaces', workspaces);
            const some = (label, one) => h('details', { toggle: (e) => { if (e.target.open) one.look(); } }, h('summary', {}, label), one.el);
            const first = h('input', { type: 'date', name: 'first' });
            const last = h('input', { type: 'date', name: 'last' });
            const all = h('input', { type: 'checkbox', name: 'everything' });
            const said = h('p', { class: 'conversations-status failed', role: 'status' });
            return h('form', {
                class: 'conversations-form', async submit(e) {
                    e.preventDefault();
                    const body = { name: name.value, reason: reason.value, people: [...people.keys()], workspaces: [...workspaces.keys()], first_day: first.value || null, last_day: last.value || null, everything: all.checked };
                    const named = body.people.length || body.workspaces.length || body.first_day || body.last_day;
                    if (Boolean(named) === all.checked) { said.textContent = named ? 'Choose what is held, or everything, not both.' : 'Choose people, workspaces or days, or tick “Everything”.'; return; }
                    const wrong = await send('POST', '/holds', body, 'Nothing that it covers is deleted from now on.');
                    if (wrong) said.textContent = wrong;
                },
            },
            field('Name', name, 'So that you find it again.'),
            field('Reason', reason, 'Administrators and auditors can read it. The people it is about aren\'t told by NETTRADES.'),
            some('Only of some people', who), some('Only in some workspaces', where),
            h('div', { class: 'conversations-days' }, field('From (optional)', first), field('To (optional)', last)),
            h('label', { class: 'conversations-tick' }, all, ' Everything, of everybody'),
            h('p', { class: 'conversations-hint' }, 'What you choose counts together: these people, in these workspaces, in this time.'),
            h('div', { class: 'conversations-buttons' }, submit('Hold them'), button('Cancel', cancel)), said);
        }

        /** What a hold covers and why, and why it was ended. */
        const holdSaid = (hold, state) => h('span', {}, h('strong', {}, `🔒 ${hold.name}`), h('small', {}, covers(hold)), h('small', {}, `Reason: ${hold.reason}`),
            h('small', { class: hold.ends_at ? 'conversations-look' : '' }, state), hold.end_reason && h('small', {}, `Why it ended: ${hold.end_reason}`));

        /** Asks why, then ends it. */
        function endForm(hold, cancel) {
            const reason = h('textarea', { name: 'end_reason', required: true, maxlength: 2000, rows: 2 });
            const said = h('p', { class: 'conversations-status failed', role: 'status' });
            return h('form', {
                class: 'conversations-form', async submit(e) {
                    e.preventDefault();
                    const wrong = await send('POST', `/holds/${hold.hold_id}/end`, { reason: reason.value }, `“${hold.name}” ends in ${data.grace_days} days. Then the rules count again.`);
                    if (wrong) said.textContent = wrong;
                },
            },
            field('Why does it end?', reason, 'It stays with the hold. Administrators and auditors can read it.'),
            h('div', { class: 'conversations-buttons' }, submit('End the hold'), button('Cancel', cancel)), said);
        }

        function holdRow(hold) {
            const asking = h('div', {});
            const end = button('End', () => {
                asking.replaceChildren(endForm(hold, () => { asking.replaceChildren(); end.focus(); }));
                asking.querySelector('textarea').focus();
            });
            return h('li', {}, h('div', { class: 'conversations-row' },
                holdSaid(hold, hold.ends_at ? `Ended by ${hold.ended_by}. It still holds until ${day(hold.ends_at)}.` : `Since ${day(hold.created_at)}, by ${hold.created_by}`),
                data.may_change && h('span', { class: 'conversations-buttons' }, hold.ends_at
                    ? button('Go on holding', () => send('POST', `/holds/${hold.hold_id}/go-on`, undefined, `“${hold.name}” goes on.`))
                    : end)), asking);
        }

        function holdsPart() {
            const making = h('div', {});
            const offer = () => making.replaceChildren(button('New hold', () => {
                making.replaceChildren(holdForm(() => { offer(); making.querySelector('button').focus(); }));
                making.querySelector('input').focus();
            }));
            if (data.may_change) offer();
            return h('section', {},
                h('h4', {}, 'Holds'),
                h('p', { class: 'conversations-hint' }, 'For a legal matter. What a hold covers isn\'t deleted, whatever the rules say and whatever people delete.'),
                data.rules.some((r) => r.unrecorded) && h('p', { class: 'conversations-hint conversations-look' }, '⚠️ Chats without a record are allowed. A hold can\'t cover them, because nobody keeps them.'),
                data.holds.some((x) => x.people.length || x.workspaces.length) && h('p', { class: 'conversations-hint conversations-look' }, `⚠️ ${NOT_ON_NODES}`),
                data.holds.length ? h('ul', { class: 'conversations-list' }, data.holds.map(holdRow)) : h('p', {}, 'There is none.'),
                data.past_holds.length > 0 && h('details', {}, h('summary', {}, 'Holds that have ended'), h('ul', { class: 'conversations-list' },
                    data.past_holds.map((hold) => h('li', {}, holdSaid(hold, `Until ${day(hold.ends_at)}. Ended by ${hold.ended_by}.`))))),
                making);
        }

        function draw(now) {
            data = now;
            inside.replaceChildren(...[
                undecided(data) && h('div', { class: 'conversations-notice' }, h('p', {}, `⚠️ ${REMINDER}`)),
                data.waits_until && h('div', { class: 'conversations-notice' },
                    h('p', {}, `⏳ ${data.changed_by} changed the rules. More conversations are deleted from ${day(data.waits_until)} on. Until then nothing more is deleted than before.`),
                    data.may_change && button('Take it back', () => save(data.until_then, 'The rules are as they were.'))),
                rulesPart(), holdsPart(),
                h('p', { class: 'conversations-hint' }, 'A backup that was made before a conversation was deleted still has it. How long backups are kept is a setting of its own.'),
            ].filter(Boolean));
        }

        async function refresh() {
            const r = await call('GET', PATH);
            if (r.ok) draw(r.data); else inside.replaceChildren(h('p', { class: 'failed' }, failure(r)), button('Try again', refresh));
        }

        const box = h('section', { class: 'conversations-admin card' },
            h('h3', {}, 'Conversations'),
            h('p', { class: 'conversations-hint' }, 'You decide how long people\'s conversations are kept. Some laws ask you to keep records, others to delete what isn\'t needed any more: ask your lawyer which count for you. Administrators don\'t see here what people wrote.'),
            inside, status);
        box.refresh = () => { say(''); return refresh(); };
        return box;
    }

    /** A line for the first page of the administration, while nobody has chosen; else null. */
    async function reminder({ call, open }) {
        const r = await call('GET', PATH);
        if (!r.ok || !undecided(r.data) || !r.data.may_change) return null;
        return h('div', { class: 'conversations-admin conversations-notice' }, h('p', {}, `⚠️ ${REMINDER}`), button('Choose now', open));
    }

    const api = { NOT_ON_NODES, button, covers, failure, field, finder, length, many, panel, reminder, submit, told, undecided, whose };
    root.ConversationsAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
