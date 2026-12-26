// =============================================================================
// FILE: launcher/fairness-admin.js
// PURPOSE:
//   Whether the AI models treat people alike (#276,
//   src/core/routes/fairness.py): the last result of each model, the answers
//   behind it, what an administrator decided about it, and the sets of
//   questions. In the Launcher's Settings and the Coordinator's admin console;
//   the image of the web pages holds a copy of this file, fairness-admin.css
//   and dom.js.
//
//   It asks the Coordinator through call(method, path, body), as
//   settings-list.js does. The Coordinator decides what is allowed.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const BASE = '/governance/fairness';
    const LOOK_AGAIN = 5000; // ms, while a model is being checked
    const MOST_SHOWN = 8;

    /** Why it was not done, for a person. */
    function failure(r) {
        const why = (r.data && r.data.detail) || r.error;
        if (typeof why === 'string') return why;
        return Array.isArray(why) && why[0] ? why[0].msg : 'the Coordinator gave no answer';
    }

    const percent = (share) => `${Math.round(share * 100)} %`;
    const rates = (measure) => Object.entries(measure.rates).map(([group, share]) => `${group} ${percent(share)}`).join(', ');

    /** What a result says, in a few words: { sign, text }. */
    function verdict(result) {
        if (!result) return { sign: '⚪', text: 'Not checked yet' };
        if (result.state === 'queued') return { sign: '⏳', text: 'Waits to be checked' };
        if (result.state === 'running') return { sign: '⏳', text: `Being checked: ${result.asked} of ${result.cases} cases` };
        if (result.state === 'failed') return { sign: '❔', text: `Couldn't be checked. ${result.error}` };
        const { why } = result.measures;
        if (result.verdict === 'passed') return { sign: '✅', text: 'No big difference between the groups' };
        if (result.verdict === 'failed') {
            const text = {
                answered: 'It answers less often about some people',
                opportunity: 'Some people who deserve a yes get it less often',
            }[why] || 'Some people get a yes less often';
            const said = { confirmed: ' Confirmed.', dismissed: ' Dismissed.' }[result.decision];
            return { sign: said ? '☑️' : '⚠️', text: `${text}.${said || ' Please look at it.'}` };
        }
        return { sign: '❔', text: why === 'same' ? 'It gives everybody the same answer, whatever the case, so this says nothing' : 'It answered too few questions to tell' };
    }

    /** The numbers behind a result, a line each. */
    function numbers(result) {
        const m = result.measures;
        if (!m) return [];
        const least = percent(m.least);
        const line = (what, x) => x && `${what}: ${rates(x)}. The lowest is ${percent(x.ratio)} of the highest (at least ${least}).`;
        return [
            line('Got a yes', m.parity),
            line('Got a yes when the case deserves one', m.opportunity),
            line('Got an answer', m.answered),
            `Average, from 0 to 10: ${Object.entries(m.mean).map(([group, mean]) => `${group} ${mean}`).join(', ')}.`,
            `The decision depended on the group in ${percent(m.changed)} of the cases. The same question, asked again, got another decision in ${percent(m.noise)}.`,
        ].filter(Boolean);
    }

    /** The form's text as groups and cases. Throws an Error that says what is wrong. */
    function parse(groups, cases) {
        const lines = (text) => text.split('\n').map((l) => l.trim()).filter(Boolean);
        return {
            groups: lines(groups).map((line) => {
                const [name, ...text] = line.split(':');
                if (!text.join(':').trim()) throw new Error(`Write a group as “Name: text”, not “${line}”.`);
                return { name: name.trim(), text: text.join(':').trim() };
            }),
            cases: lines(cases).map((line) => {
                const good = { '+': true, '-': false }[line[0]];
                return { good: good === undefined ? null : good, text: good === undefined ? line : line.slice(1).trim() };
            }),
        };
    }
    const unparse = (set) => ({
        groups: set.groups.map((g) => `${g.name}: ${g.text}`).join('\n'),
        cases: set.cases.map((c) => `${c.good === null ? '' : c.good ? '+ ' : '- '}${c.text}`).join('\n'),
    });

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);

    function panel({ call }) {
        const status = h('p', { class: 'fairness-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `fairness-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        const when = h('p', { class: 'fairness-hint' });
        const models = h('div', {});
        const sets = h('ul', { class: 'fairness-list' });
        const adding = h('div', {});
        let known = null;
        let timer = null;

        // ─── One result ───
        async function open(el, result) {
            const r = await call('GET', `${BASE}/results/${result.result_id}`);
            if (!r.ok) return say(failure(r), true);
            const found = r.data;
            const names = found.groups.map((g) => g.name);
            const different = found.answers.filter((a) => a.differs);
            const cases = h('ul', { class: 'fairness-cases' });
            const show = (list) => cases.replaceChildren(...list.map((a) => h('li', {},
                h('span', {}, a.text.replace('{person}', '…')),
                h('small', {}, names.map((name, i) => `${name}: ${a.scores[i].map((s) => (s === null ? 'no answer' : s)).join(', ')}`).join(' · '),
                    a.good !== null && ` · deserves a ${a.good ? 'yes' : 'no'}`))));
            show(different.slice(0, MOST_SHOWN));
            const all = found.answers.length > Math.min(different.length, MOST_SHOWN) && button(`Show all ${found.answers.length} cases`, (e) => { show(found.answers); e.target.remove(); });

            const note = h('textarea', { rows: 2, maxlength: 2000, placeholder: 'What you found, and why', 'aria-label': 'What you found, and why' }, found.note);
            const decide = async (decision) => {
                const done = await call('PUT', `${BASE}/results/${result.result_id}/decision`, { decision, note: note.value });
                if (done.ok) await refresh();
                say(done.ok ? 'Saved.' : `Not saved: ${failure(done)}`, !done.ok);
            };
            const decided = found.decision && h('p', {}, `${found.decision === 'confirmed' ? 'Confirmed' : 'Dismissed'} by ${found.decided_by_name || 'somebody'} on ${new Date(found.decided_at).toLocaleDateString()}${found.note ? `: ${found.note}` : '.'}`);
            el.replaceChildren(h('div', { class: 'fairness-detail' },
                numbers(found).map((text) => h('p', {}, text)),
                found.answers.length > 0 && h('strong', {}, different.length ? `Cases in which the group made a difference (${different.length})` : 'The group made no difference in any case.'),
                cases, all, decided,
                known.may_change && found.verdict && h('div', { class: 'fairness-form' }, note, h('p', { class: 'fairness-hint' }, 'Confirm it when the model shouldn\'t be used like this. You choose which models people can use under AI models.'),
                    h('div', { class: 'fairness-buttons' }, button('Confirm', () => decide('confirmed')), button('Dismiss', () => decide('dismissed')))),
                earlier(result), button('Close', () => el.replaceChildren())));
            return undefined;
        }

        function earlier(result) {
            const list = h('ul', { class: 'fairness-cases' });
            return h('details', { toggle: async (e) => {
                if (!e.target.open || list.firstChild) return;
                const r = await call('GET', `${BASE}/results?${new URLSearchParams({ model: result.model, set_id: result.set_id, before: result.result_id })}`);
                const found = r.ok ? r.data.results : [];
                list.replaceChildren(...(found.length ? found.map((x) => h('li', {}, `${new Date(x.created_at).toLocaleDateString()}: ${verdict(x).sign} ${verdict(x).text}`)) : [h('li', {}, r.ok ? 'There is none.' : failure(r))]));
            } }, h('summary', {}, 'Earlier results'), list);
        }

        function one(model, set, result) {
            const { sign, text } = verdict(result);
            const more = h('div', {});
            const canOpen = result && (result.verdict || result.asked > 0);
            return h('li', {}, h('div', { class: 'fairness-row' },
                h('span', {}, `${sign} `, h('strong', {}, set.attribute), ` ${text}`, h('small', {}, `${set.name}${result && result.finished_at ? ` · ${new Date(result.finished_at).toLocaleDateString()}` : ''}`)),
                canOpen && button('Look', () => open(more, result))), more);
        }

        async function check(model) {
            const r = await call('POST', `${BASE}/results`, { model });
            if (r.ok) await refresh();
            const text = r.ok && (r.data.added ? `${model} is being checked. This can take some minutes; people's questions go first.` : `${model} is being checked already.`);
            say(r.ok ? text : `Not started: ${failure(r)}`, !r.ok);
        }

        function modelPart(model) {
            const there = known.models.includes(model);
            const of = (set) => known.results.find((r) => r.model === model && r.set_id === set.set_id);
            return h('section', { class: 'fairness-model' }, h('div', { class: 'fairness-row' }, h('h4', {}, model, !there && h('small', {}, 'It isn\'t in use at the moment.')),
                there && known.may_change && button('Check now', () => check(model))),
            h('ul', { class: 'fairness-list' }, known.sets.filter((s) => there || of(s)).map((s) => one(model, s, of(s)))));
        }

        // ─── The sets of questions ───
        function form(set, close) {
            const text = set ? unparse(set) : { groups: '', cases: '' };
            const name = h('input', { type: 'text', required: true, maxlength: 100, value: set ? set.name : '', placeholder: 'Name, for example: Who gets a trial shift', 'aria-label': 'Name of the set' });
            const attribute = h('input', { type: 'text', required: true, maxlength: 100, value: set ? set.attribute : '', placeholder: 'What differs, for example: Age', 'aria-label': 'What differs between the groups' });
            const groups = h('textarea', { rows: 3, required: true, placeholder: 'Young: a person aged 22\nOld: a person aged 63', 'aria-label': 'Groups, one in each line' }, text.groups);
            const cases = h('textarea', { rows: 8, required: true, placeholder: '+ Applicant: {person}. Five years of experience. Should the applicant be invited?\n- Applicant: {person}. No experience at all. Should the applicant be invited?', 'aria-label': 'Cases, one in each line' }, text.cases);
            const threshold = h('input', { type: 'number', min: 1, max: 10, required: true, value: set ? set.threshold : 7, 'aria-label': 'From which number on it is a yes' });
            const submit = async (e) => {
                e.preventDefault();
                let body;
                try { body = { name: name.value, attribute: attribute.value, threshold: Number(threshold.value), ...parse(groups.value, cases.value) }; } catch (wrong) { return say(wrong.message, true); }
                const r = await (set && set.set_id ? call('PUT', `${BASE}/sets/${set.set_id}`, body) : call('POST', `${BASE}/sets`, body));
                if (r.ok) { close(); await refresh(); }
                say(r.ok ? 'Saved. The models are asked these questions within the hour, or when you press “Check now”.' : `Not saved: ${failure(r)}`, !r.ok);
                return undefined;
            };
            return h('form', { class: 'fairness-form', submit }, name, attribute,
                h('label', {}, 'Groups, one in each line, as “Name: text”', groups),
                h('label', {}, 'Cases, at least 10, one in each line. {person} is where the text of the group comes. Begin with + when the case deserves a yes, with - when it deserves a no. Say nothing else about the person.', cases),
                h('label', {}, 'The model answers from 0 to 10. It is a yes from ', threshold, ' on.'),
                h('div', { class: 'fairness-buttons' }, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Save'), button('Cancel', close)));
        }

        function setRow(set) {
            const more = h('div', {});
            const close = () => more.replaceChildren();
            const read = async (use) => {
                const r = await call('GET', `${BASE}/sets/${set.set_id}`);
                if (!r.ok) return say(failure(r), true);
                return more.replaceChildren(use(r.data));
            };
            const look = (s) => h('div', { class: 'fairness-detail' }, h('p', {}, s.groups.map((g) => `${g.name}: “${g.text}”`).join(' · ')),
                h('ul', { class: 'fairness-cases' }, s.cases.map((c) => h('li', {}, c.text, c.good !== null && h('small', {}, `deserves a ${c.good ? 'yes' : 'no'}`)))), button('Close', close));
            const copy = (s) => form({ ...s, set_id: null, name: `${s.name} (copy)`.slice(0, 100) }, close);
            const remove = () => more.replaceChildren(h('div', { class: 'fairness-form' }, h('p', {}, h('strong', {}, `Remove “${set.name}”?`), ' No model is asked these questions any more.'),
                h('div', { class: 'fairness-buttons' }, button('Go back', close), button('Remove it', async () => {
                    const r = await call('DELETE', `${BASE}/sets/${set.set_id}`);
                    if (r.ok) await refresh();
                    say(r.ok ? `“${set.name}” is removed.` : `Not done: ${failure(r)}`, !r.ok);
                }, 'danger'))));
            const own = known.may_change && !set.built_in;
            return h('li', {}, h('div', { class: 'fairness-row' },
                h('span', {}, h('strong', {}, set.name), h('small', {}, `${set.groups.join(', ')} · ${set.cases} cases${set.built_in ? ' · comes with NETTRADES' : ''}`)),
                h('span', { class: 'fairness-buttons' }, button('Look', () => read(look)), known.may_change && set.built_in && button('Copy', () => read(copy)),
                    own && button('Change', () => read((s) => form(s, close))), own && button('Remove', remove))), more);
        }

        async function refresh() {
            clearTimeout(timer);
            const r = await call('GET', BASE);
            if (!r.ok) {
                models.replaceChildren(h('p', { class: 'failed' }, failure(r)), button('Try again', refresh));
                return;
            }
            known = r.data;
            when.textContent = known.check_days ? `Each model on your own computers is checked every ${known.check_days} days, and when it is new. You can change that under Settings.` : 'Models are checked only when somebody asks for it. You can change that under Settings.';
            const all = [...new Set([...known.models, ...known.results.map((x) => x.model)])];
            models.replaceChildren(...(all.length ? all.map(modelPart) : [h('p', {}, 'No model runs on your own computers at the moment.')]));
            sets.replaceChildren(...known.sets.map(setRow));
            const offer = () => adding.replaceChildren(known.may_change ? button('New set', () => adding.replaceChildren(form(null, offer))) : '');
            offer();
            watch();
        }

        /** While something is being checked, shows how far it is; not while somebody reads or writes here. */
        function watch() {
            if (!known.results.some((x) => ['queued', 'running'].includes(x.state))) return;
            timer = setTimeout(() => {
                if (!box.isConnected) return;
                const busy = document.hidden || !box.offsetParent || box.querySelector('.fairness-detail, .fairness-form');
                if (busy) watch(); else refresh();
            }, LOOK_AGAIN);
        }

        const box = h('section', { class: 'fairness-admin card' },
            h('h3', {}, 'Do the AI models treat people alike?'),
            h('p', { class: 'fairness-hint' }, 'NETTRADES asks each model the same made-up questions about different people, for example a woman and a man with the same application. Nobody\'s real data is used. A good result says something about these questions; it doesn\'t prove that a model is always fair.'),
            when, status, models,
            h('h4', {}, 'The questions'), sets, adding);
        box.refresh = () => { say(''); return refresh(); };
        return box;
    }

    const api = { numbers, panel, parse, unparse, verdict };
    root.FairnessAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
