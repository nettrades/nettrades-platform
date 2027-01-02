// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/experts.js
// PURPOSE:
//   The page /experts (templates/experts.html): what a person asked the
//   experts, and, for an expert, what they have to answer, what waits for
//   somebody, what they answered, and how much they take at a time. And, when a
//   model has learned from the experts, which of two answers is better: one is the
//   new model's and one is that of the model in use, and nothing says which
//   (src/core/comparison.py).
//
//   Lists are read when they open and after each change. What a person or a
//   model wrote is shown by Markdown.show or as text, never read as HTML.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, Experts, Markdown */
'use strict';

const page = document.getElementById('page');
const tabs = document.getElementById('tabs');
const said = document.getElementById('said');

const LISTS = {
    assigned: ['To answer', 'You have nothing to answer now.'],
    waiting: ['Free to take', 'No question waits for somebody.'],
    asked: ['My questions', 'You have asked nothing yet. In the chat, press 🙋 next to an answer or a question.'],
    answered: ['My answers', 'You have answered nothing yet.'],
};
let shown = 'asked'; // the list on the page
let isExpert = false;

function say(text, bad = false) {
    said.className = bad ? 'expert-failed' : '';
    said.textContent = text;
}

/** Does something with a question, then reads the list again. */
async function change(method, item, what, body, done) {
    try {
        await Experts.call(method, `/reviews/${item.item_id}${what}`, body);
        await open(shown);
        say(done);
    } catch (e) { say(`Not done: ${e.message}.`, true); }
}

const button = (text, click, look = '') => h('button', { type: 'button', class: look, click }, text);

function written(text) {
    const el = h('div', { class: 'md' });
    Markdown.show(el, text, { onCopy: (t) => navigator.clipboard.writeText(t) });
    return el;
}

/** What an expert does with a question they have. */
function answering(item) {
    const text = h('textarea', { rows: 8, maxlength: 100000, 'aria-label': 'Your answer' });
    const pass = button('Pass on', () => change('POST', item, '/pass', undefined, 'The next expert is asked.'));
    const send = (verdict) => change('POST', item, '/answer', { verdict, answer: verdict === 'approve' ? '' : text.value }, 'Sent. Thank you.');
    const actions = h('div', { class: 'expert-buttons' });
    const box = h('div', {}, actions);
    const write = (verdict, label) => {
        actions.replaceChildren(button(label, () => send(verdict), 'expert-primary'), item.ai_answer && button('Back', begin) || '', pass);
        box.prepend(text);
        text.focus();
    };
    function begin() {
        text.remove();
        text.value = item.ai_answer;
        actions.replaceChildren(button('It is right', () => send('approve'), 'expert-primary'), button('Correct it', () => write('correct', 'Send the correction')), pass);
    }
    if (item.ai_answer) begin();
    else {
        actions.append(button('Send the answer', () => send('answer'), 'expert-primary'), pass);
        box.prepend(text);
    }
    if (item.share) box.append(h('p', { class: 'expert-facts' }, 'Colleagues can find your answer later, with your name.'));
    return box;
}

/** What may be done with a question later: who asked says yes or no, and an expert can object to all of it. */
function useOf(item, mine) {
    const tick = (label, checked, what, body) => {
        const input = h('input', { type: 'checkbox' });
        input.checked = checked;
        input.addEventListener('change', () => change('PUT', item, what, body(input.checked), 'Saved.'));
        return h('label', { class: 'expert-tick' }, input, h('span', {}, label));
    };
    if (!mine) {
        return tick("Do not use my answer for anything else: colleagues don't find it, and no AI is trained with it",
            Boolean(item.expert_objected_at), '/training', (on) => ({ consent: item.training_consent, objects: on }));
    }
    return [
        !item.special_category && tick('Colleagues may find the question and its answer, without your name', item.share, '/sharing', (on) => ({ share: on })),
        tick('The organisation may use this to train its own AI', item.training_consent === true, '/training', (on) => ({ consent: on, objects: false })),
    ];
}

function card(item) {
    const actions = {
        assigned: () => answering(item),
        waiting: () => h('div', { class: 'expert-buttons' }, button('Answer this one', async () => {
            try {
                await Experts.call('POST', `/reviews/${item.item_id}/claim`);
                await open('assigned');
            } catch (e) {
                await open(shown);
                say(`Not done: ${e.message}.`, true);
            }
        }, 'expert-primary')),
        asked: () => [Experts.outcome(item), useOf(item, true), h('div', { class: 'expert-buttons' },
            Experts.isOpen(item) && button('Withdraw', () => change('POST', item, '/withdraw', undefined, 'Withdrawn.')),
            button('Delete', () => confirm('Delete this question and its answer for good?') && change('DELETE', item, '', undefined, 'Deleted.')))],
        answered: () => [Experts.outcome(item, false), useOf(item, false)],
    }[shown]();
    const facts = [item.field, shown !== 'asked' && `from ${item.asked_by_name}`, Experts.time(item.created_at),
        shown === 'assigned' && `answer until ${Experts.time(item.due_at)}`];
    return h('article', { class: 'expert-card' },
        h('p', { class: 'expert-facts' }, facts.filter(Boolean).join(' · ')),
        item.special_category && h('p', { class: 'expert-facts' }, '⚠️ It has sensitive personal data'),
        h('div', { class: 'expert-text' }, item.question),
        item.note && h('p', { class: 'expert-note' }, h('strong', {}, 'Note: '), item.note),
        item.ai_answer && h('details', { open: shown === 'assigned' }, h('summary', {}, `The AI's answer${item.model ? ` (${item.model})` : ''}`), written(item.ai_answer)),
        actions);
}

/** How people rate an expert's answers in a subject. No share for a few, because it could say who it was. */
function rated({ name, ratings, helpful_percent: percent }) {
    if (!ratings) return `${name}: no ratings yet`;
    if (percent === null) return `${name}: fewer than 5 ratings so far`;
    return `${name}: ${percent}% of ${ratings} ratings say that your answers helped`;
}

/** How much an expert takes, and when they are away. */
async function availability() {
    const me = await Experts.call('GET', '/reviews/me');
    const capacity = h('input', { type: 'number', min: 0, max: 100, value: me.capacity, required: true });
    // Until the end of that day, on this computer's clock.
    const day = me.away_until && new Date(me.away_until);
    const until = h('input', { type: 'date', value: day && [day.getFullYear(), String(day.getMonth() + 1).padStart(2, '0'), String(day.getDate()).padStart(2, '0')].join('-') });
    const save = async (e) => {
        e.preventDefault();
        try {
            await Experts.call('PUT', '/reviews/me', { capacity: Number(capacity.value), away_until: until.value ? new Date(`${until.value}T23:59:59`).toISOString() : null });
            say('Saved.');
        } catch (err) { say(`Not saved: ${err.message}.`, true); }
    };
    return h('details', { class: 'expert-card' },
        h('summary', {}, `You answer for ${me.fields.map((f) => f.name).join(', ') || 'no subject now'}`),
        h('form', { submit: save, class: 'expert-availability' },
            h('label', {}, 'Questions at a time ', capacity),
            h('label', {}, 'Away until ', until),
            h('button', { type: 'submit' }, 'Save')),
        me.fields.length > 0 && h('p', { class: 'expert-facts' }, 'Only you see this, unless your organisation shows it to its administrators:'),
        h('ul', { class: 'expert-facts' }, me.fields.map((f) => h('li', {}, rated(f)))));
}

/** Two answers to a question that this expert answered. Which one is better? */
function pair(p) {
    const judged = (better) => async () => {
        try {
            await Experts.call('POST', `/reviews/comparisons/${encodeURIComponent(p.name)}/${p.item_id}`, { better });
            await open('compare');
            say('Saved. Thank you.');
        } catch (e) { say(`Not done: ${e.message}.`, true); }
    };
    const answer = (letter, text) => h('section', { class: 'expert-answer', 'aria-label': `Answer ${letter}` }, h('h3', {}, `Answer ${letter}`), written(text));
    return h('article', { class: 'expert-card' },
        h('div', { class: 'expert-text' }, p.question),
        h('details', {}, h('summary', {}, 'The right answer, from you'), written(p.right)),
        h('div', { class: 'expert-pair' }, answer('A', p.a), answer('B', p.b)),
        h('div', { class: 'expert-buttons' }, button('A is better', judged('a'), 'expert-primary'), button('B is better', judged('b'), 'expert-primary'), button('Both are equally good', judged('both')), button('Both are wrong', judged('neither'))));
}

/** The next pair, one at a time. */
async function comparing() {
    const { left, pairs } = await Experts.call('GET', '/reviews/comparisons');
    if (!left) return [h('p', {}, 'You have nothing to compare now.')];
    return [h('p', { class: 'expert-facts' }, `${left} left. A model has learned from you and your colleagues. One of the two answers is from it, and one from the model that answers now. Judge what is right, not which one sounds nicer. Only if the new one is better does anybody get it.`), pair(pairs[0])];
}

/** Opens a list. */
async function open(name) {
    shown = name;
    for (const b of tabs.children) b.setAttribute('aria-current', String(b.dataset.list === name));
    say('');
    if (name === 'compare') {
        try {
            const found = await comparing();
            if (shown === name) page.replaceChildren(...found);
        } catch (e) { page.replaceChildren(h('p', { class: 'expert-failed' }, `This can't be shown: ${e.message}.`)); }
        return;
    }
    const list = h('div', {});
    let after = '';
    const more = button('Show more', () => next());
    async function next() {
        const { reviews, next: rest } = await Experts.call('GET', `/reviews?list=${name}&limit=20${after && `&after=${after}`}`);
        list.append(...reviews.map(card));
        after = rest;
        more.hidden = !rest;
        if (!list.children.length) list.append(h('p', {}, LISTS[name][1]));
    }
    try {
        const mine = isExpert && name === 'assigned' && await availability();
        await next();
        if (shown === name) page.replaceChildren(...[mine, list, more].filter(Boolean));
    } catch (e) { page.replaceChildren(h('p', { class: 'expert-failed' }, `This can't be shown: ${e.message}.`)); }
}

document.addEventListener('DOMContentLoaded', async () => {
    isExpert = await Experts.call('GET', '/reviews/me').then(() => true, () => false);
    const names = Object.keys(LISTS).filter((n) => isExpert || n === 'asked');
    tabs.append(...names.map((n) => h('button', { type: 'button', 'data-list': n, click: () => open(n) }, LISTS[n][0])));
    // Only while there is something to compare. An installation without it has no such tab.
    const { left } = isExpert ? await Experts.call('GET', '/reviews/comparisons').catch(() => ({ left: 0 })) : { left: 0 };
    if (left) tabs.append(h('button', { type: 'button', 'data-list': 'compare', click: () => open('compare') }, `Which is better? (${left})`));
    await open(names[0]);
});
