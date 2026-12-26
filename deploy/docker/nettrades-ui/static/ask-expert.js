// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/ask-expert.js
// PURPOSE:
//   Asking an expert of the organisation (#238), for the chat (chat.js) and
//   the page /experts (experts.js):
//
//     const item = await Experts.ask({ question, aiAnswer, model });  // a form
//     Experts.outcome(item)    // what has become of it, as an element
//     Experts.before(found)    // what experts answered before, as an element
//     Experts.thumbs(rating, send)   // 👍 and 👎; send(true, false or null)
//     await Experts.call('GET', '/reviews?list=asked')
//
//   The form says who will see the question before it is sent.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, Markdown */

(function (root) {
    'use strict';

    /** One request to the Coordinator, which the app passes on (app/experts.py). Throws an Error for a person. */
    async function call(method, path, body, workspace) {
        let r;
        try {
            r = await fetch(`/ui/experts${path}`, {
                method,
                headers: { 'Content-Type': 'application/json', ...(workspace && { 'X-NETTRADES-Workspace': workspace }) },
                body: body === undefined ? undefined : JSON.stringify(body),
            });
        } catch { throw new Error('the connection was lost'); }
        const data = await r.json().catch(() => ({}));
        if (r.ok) return data;
        const said = r.status === 401 ? 'you are not signed in any more' : data.detail || data.error?.message;
        throw Object.assign(new Error(typeof said === 'string' ? said : `HTTP ${r.status}`), { status: r.status });
    }

    const field = (label, input) => h('label', { class: 'expert-field' }, h('span', {}, label), input);
    const tick = (label) => {
        const input = h('input', { type: 'checkbox' });
        return [input, h('label', { class: 'expert-tick' }, input, h('span', {}, label))];
    };

    /**
     * The form for a question. A promise of the item, or of null when the
     * person closes the form.
     */
    async function ask({ question = '', aiAnswer = '', model = '', workspace = '' }) {
        const [{ fields }, me] = await Promise.all([call('GET', '/review-fields'), call('GET', '/identity/me')]);
        const workspaces = Object.entries(me.workspace_names || {});
        return new Promise((resolve) => {
            let item = null;
            const subject = h('select', { required: true, change: () => tell() },
                fields.length > 1 && h('option', { value: '' }, 'Choose a subject'),
                fields.map((f) => h('option', { value: f.field_id }, f.name)));
            const about = h('small', {});
            const where = h('select', { required: true }, workspaces.map(([id, name]) => h('option', { value: id }, name)));
            if (workspace) where.value = workspace;
            const text = h('textarea', { rows: 4, required: true, maxlength: 50000 });
            text.value = question;
            const remark = h('textarea', { rows: 2, maxlength: 5000, placeholder: 'For example: is the last paragraph right?' });
            const [sensitive, sensitiveRow] = tick('It has sensitive personal data, for example about health, religion or a trade union');
            const [training, trainingRow] = tick("The organisation may later use this question and its answer to train its own AI. You can change this at any time");
            const [share, shareRow] = tick('Colleagues may find the question and its answer later, without your name');
            share.checked = true;
            // What is sensitive is never shared.
            sensitive.addEventListener('change', () => { share.disabled = sensitive.checked; share.checked = !sensitive.checked; tell(); });
            share.addEventListener('change', () => tell());
            where.addEventListener('change', () => tell());
            const seen = h('p', { class: 'expert-seen' });
            const failed = h('p', { class: 'expert-failed', role: 'alert' });
            const send = h('button', { type: 'submit', class: 'expert-primary' }, 'Ask');
            const close = h('button', { type: 'button', click: () => dialog.close() }, 'Cancel');

            function tell() {
                const chosen = fields.find((f) => f.field_id === subject.value);
                about.textContent = chosen?.about || '';
                seen.textContent = `Who sees it: the experts${chosen ? ` for ${chosen.name}` : ''}. They get what is on this form, and nothing else of the conversation.${share.checked ? ` Once it is answered, ${workspaces.length > 1 ? `everybody in the workspace ${where.selectedOptions[0].text}` : 'your colleagues'} can find it.` : ''}`;
            }

            async function submit(e) {
                e.preventDefault();
                send.disabled = true;
                failed.textContent = '';
                try {
                    item = await call('POST', '/reviews', {
                        field_id: subject.value, question: text.value, ai_answer: aiAnswer, model, note: remark.value,
                        special_category: sensitive.checked, training_consent: training.checked || null, share: share.checked,
                    }, where.value);
                    dialog.close();
                } catch (err) {
                    failed.textContent = `Not sent: ${err.message}.`;
                    send.disabled = false;
                }
            }

            const dialog = h('dialog', { class: 'expert-dialog', 'aria-label': 'Ask an expert', close: () => { dialog.remove(); resolve(item); } },
                fields.length ? h('form', { submit },
                    h('h2', {}, 'Ask an expert'),
                    field('Subject', subject), about,
                    workspaces.length > 1 && field('Workspace', where),
                    field('Your question', text),
                    aiAnswer && h('details', {}, h('summary', {}, "The AI's answer, which goes with it"), h('div', { class: 'expert-text' }, aiAnswer)),
                    field('What should the expert know? (optional)', remark),
                    sensitiveRow, shareRow, trainingRow, seen, failed,
                    h('div', { class: 'expert-buttons' }, send, close))
                    : [h('h2', {}, 'Ask an expert'), h('p', {}, "There are no subjects yet. Your administrator can add them, under Experts in the admin console."),
                        h('div', { class: 'expert-buttons' }, close)]);
            tell();
            document.body.append(dialog);
            dialog.showModal();
        });
    }

    const isOpen = (item) => item.state === 'waiting' || item.state === 'asked';
    const time = (t) => new Date(t).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });

    /** One line: what has become of a question. */
    function told(item) {
        const who = item.answered_by_name || 'An expert';
        return {
            waiting: `⏳ Waiting for an expert for ${item.field}`,
            asked: `🙋 ${item.assigned_to_name || 'An expert'} has your question, until ${item.due_at && time(item.due_at)}. Then the next expert is asked.`,
            answered: { approve: `✅ ${who} confirms the answer`, correct: `✏️ ${who} corrects the answer`, answer: `🙋 ${who} answers` }[item.verdict],
            withdrawn: 'You withdrew this question',
        }[item.state] || '';
    }

    /**
     * Did it help? Two buttons that show what the person said; pressing the
     * same one again takes it back. send() tells the Coordinator, and returns
     * a promise.
     */
    function thumbs(rating, send) {
        const failed = h('span', { class: 'expert-failed', role: 'alert' });
        const buttons = [[true, '👍', 'It helped'], [false, '👎', "It didn't help"]].map(([value, sign, title]) => {
            const b = h('button', { type: 'button', class: 'thumb', title, 'aria-label': title, 'aria-pressed': String(rating === value) }, sign);
            b.addEventListener('click', async () => {
                const said = b.getAttribute('aria-pressed') === 'true' ? null : value;
                for (const x of buttons) x.disabled = true;
                failed.textContent = '';
                try {
                    await send(said);
                    buttons.forEach((x, i) => x.setAttribute('aria-pressed', String(said === (i === 0))));
                } catch (e) { failed.textContent = `Not saved: ${e.message}.`; }
                for (const x of buttons) x.disabled = false;
            });
            return b;
        });
        return h('span', { class: 'thumbs' }, buttons, failed);
    }

    /** The same for an answer of an expert; one's own answer has none. */
    const rateExpert = (id, answer) => h('p', { class: 'expert-facts' }, 'Did it help? ', thumbs(answer.my_rating, async (helpful) => {
        await call('PUT', `/ratings/reviews/${id}`, { helpful });
        answer.my_rating = helpful;
    }));

    /** What has become of a question, with the expert's answer. */
    function outcome(item, mayRate = true) {
        const answer = item.state === 'answered' && item.answer && h('div', { class: 'md' });
        if (answer) Markdown.show(answer, item.answer, { onCopy: (t) => navigator.clipboard.writeText(t) });
        return h('div', { class: `expert-outcome ${item.verdict || ''}` }, h('p', { class: 'expert-told' }, told(item)), answer,
            mayRate && item.state === 'answered' && rateExpert(item.item_id, item));
    }

    /** What experts answered to a similar question before, each closed until somebody opens it. */
    function before(found) {
        return h('div', { class: 'expert-outcome answer' },
            h('p', { class: 'expert-told' }, '📚 An expert answered a similar question before'),
            found.map((f) => {
                const answer = h('div', { class: 'md' });
                Markdown.show(answer, f.answer, { onCopy: (t) => navigator.clipboard.writeText(t) });
                return h('details', {},
                    h('summary', {}, f.question.length > 200 ? `${f.question.slice(0, 200)}…` : f.question),
                    answer,
                    h('p', { class: 'expert-facts' }, `${f.author_name || 'An expert'}, ${time(f.made_at)}`),
                    !f.mine && rateExpert(f.source_id, f));
            }));
    }

    root.Experts = { ask, before, call, isOpen, outcome, thumbs, time, told };
})(window);
