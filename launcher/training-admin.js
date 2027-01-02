// =============================================================================
// FILE: launcher/training-admin.js
// PURPOSE:
//   Training a model with the organisation's own examples (#945,
//   src/core/training.py). For the Launcher (Organisation) and the Coordinator's
//   admin console:
//     TrainingAdmin.panel({ call })
//
//   OPTIONAL. Nothing of it is on the server until somebody presses "Add training",
//   so the page first says what it is for, what it needs, and that it can be
//   removed again. Then it shows three things, in the order of the work: the
//   examples, a new training, and the trainings.
//
//   AUTOMATIC UNLESS SOMEBODY CHOOSES. A name, a file and a model are enough. The
//   server picks its graphics cards itself (fits() in scripts/train.py), and the
//   page says what that will be (where()). Everything else is under "More settings",
//   and each option has an explanation (explain.js).
//
//   A program on the server does the work and comes for an order once a minute, so
//   the page says what waits and looks again until it is done. It looks as the
//   connections do (connections-admin.css) and uses what the page of the models
//   has (models-admin.js). The image of the web pages holds a copy of this file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, explained, ModelsAdmin */

(function (root) {
    'use strict';

    const { button, failure, size, LOOK_AGAIN, LOOK_FOR } = typeof ModelsAdmin === 'undefined' ? require('./models-admin') : ModelsAdmin;

    const MAX_FILE = 8 * 1024 * 1024; // MAX_TEXT in src/core/training.py
    const EXAMPLE = '{"messages": [{"role": "user", "content": "Can I return it after 20 days?"}, {"role": "assistant", "content": "Yes. You have 30 days. Bring the receipt."}]}';
    const DOING = { install: 'Training is being added', uninstall: 'Training is being removed', start: 'A training starts:', stop: 'It stops', go_on: 'A training goes on:', delete: 'It deletes', ask: 'The new model is asked what it has never seen:', offer: 'It puts this among the models:', folder: 'It makes the folder for a data centre:' };
    const WORKS = {
        install: ['Training is being added', 'It downloads and builds it: 10 to 30 minutes. You can leave this page.', 'Training couldn\'t be added'],
        uninstall: ['Training is being removed', 'Some minutes. Trainings and models stay.', 'Training couldn\'t be removed'],
        ask: ['The new model answers the questions that were kept back', 'On the processor, so the model that answers people goes on. Some minutes, with a large model an hour.', 'The comparison couldn\'t be made'],
        folder: ['The folder for a data centre is being made', 'Some minutes, more with a large model.', 'The folder couldn\'t be made'],
    };
    const DONE = { delete: 'is deleted.', offer: 'is among the models of the server now.' };
    const PHASES = { prepares: 'Downloads the model if it isn\'t here, and prepares it', trains: 'Trains', finishes: 'Makes the model file, some minutes' };
    // What can be set, with what is right most of the time (scripts/train.py).
    const SETTINGS = [
        ['epochs', 'How often it reads all examples', '', 'Leave it empty: it ends by itself when it no longer gets better. Some of the examples are kept aside for that, and never learned. Too often, and it repeats the examples instead of learning from them. (Epochs)', { min: 1, max: 100, placeholder: 'Automatic' }],
        ['batch', 'Examples at the same time', '', 'Leave it empty: it takes as many as the graphics memory has room for, which is the fastest. The result is the same with any number. (Batch size)', { min: 1, max: 32, placeholder: 'Automatic' }],
        ['rank', 'How much it can learn in all', 16, 'The size of the part that learns. 16 is enough for a tone or a form. More helps only with thousands of examples, and needs more memory. (LoRA rank)', { min: 4, max: 128 }],
        ['length', 'Longest example, in tokens', 2048, 'A word is one or two tokens. Longer ones are left out. The more you allow, the more graphics memory it needs.', { min: 128, max: 32768 }],
        ['rate', 'How much it learns from each example', 0.0002, 'Take less, for example 0.0001, when the model has forgotten things that it could do before. Take more when it has learned nothing. (Learning rate)', { min: 0.000001, max: 0.01, step: 'any' }],
    ];

    /** Seconds, as somebody would say them. */
    function soon(seconds) {
        if (seconds === null || seconds === undefined) return '';
        const minutes = seconds / 60;
        if (minutes < 1) return 'less than a minute left';
        return minutes < 90 ? `about ${Math.round(minutes)} min left` : `about ${Math.round(minutes / 60)} hours left`;
    }

    /**
     * What the server would train this model on: { on, text }. on is 'card',
     * 'room' (when its own model makes room), 'processor', or '' when it can't.
     * The same rule as fits() in scripts/train.py, which has the last word.
     */
    function where(report, model) {
        const { cards } = report;
        const needs = model.card_gb;
        const all = (key) => Math.max(...cards.map((c) => c[key]), cards.reduce((sum, c) => sum + c[key], 0) - (cards.length - 1));
        const names = [...new Set(cards.map((c) => c.name))].join(' and ');
        if (cards.length && Math.min(...cards.map((c) => c.driver)) < report.driver) return { on: '', text: `The NVIDIA driver is too old. Training needs ${report.driver} or newer.` };
        if (cards.length && all('free') >= needs) return { on: 'card', text: `On the graphics card of this server (${names}).` };
        if (cards.length && report.answering.length && all('total') >= needs) return { on: 'room', text: `On the graphics card of this server (${names}), when the model that answers people makes room.` };
        const small = report.memory_gb >= model.memory_gb && model.card_gb <= 2; // others would take days
        if (!cards.length && small) return { on: 'processor', text: 'On the processor, because this server has no NVIDIA graphics card. That is for trying it out.' };
        return { on: '', text: cards.length ? `This model needs ${needs} GB of free graphics memory. ${Math.max(0, all('free')).toFixed(1)} GB are free.` : 'This model needs an NVIDIA graphics card. This server has none.' };
    }

    /** A name for the next training that isn't taken. */
    function freeName(trainings, learned = {}) {
        const taken = new Set([...trainings.map((t) => t.name), ...Object.keys(learned)]);
        let number = 1;
        while (taken.has(`our-answers-${number}`)) number += 1;
        return `our-answers-${number}`;
    }

    const plural = (n, one) => `${n.toLocaleString('en')} ${one}${n === 1 ? '' : 's'}`;

    /** What the last order did: [text, whether it failed], or null when the page shows it anyway. */
    function said(result) {
        if (!result.ok) return [`Not done. ${result.why}`, true];
        return DONE[result.what] ? [`${result.name} ${DONE[result.what]}`, false] : null;
    }

    /** How a new model compares with the one in use (src/core/comparison.py). */
    function compared(c) {
        if (!c) return 'It learned from your experts. Before people can get it, compare it with the model in use.';
        const { trained, in_use: worse, both, neither, open } = c.counts;
        const judged = trained + worse + both + neither;
        const result = `Of ${plural(judged, 'answer')} judged by your experts, ${trained} ${trained === 1 ? 'is' : 'are'} better than those of ${c.in_use}, ${worse} worse, ${both} equally good, and ${neither} of both wrong.`;
        return {
            server: 'The new model is asked the questions that were kept back.',
            coordinator: 'The model in use is asked the same questions.',
            failed: `The comparison wasn't completed: ${c.why}`,
            experts: {
                open: `Your experts say which answers are better, without knowing which model wrote them: ${judged} of ${judged + open} are judged.`,
                better: `✅ It is better. ${result}`,
                not_better: `It isn't clearly better, so people don't get it. ${result} More or better examples can help.`,
                forgot: 'It has lost what it knew before, so people don\'t get it. Train again, and let it learn less from each example.',
            }[c.verdict],
        }[c.state];
    }

    /** A button that says what it does when the mouse is over it. */
    function tipped(title, made) {
        made.title = title;
        return made;
    }

    /** What became of a file that was added. */
    function kept(added) {
        return [`${plural(added.good, 'example')} can be used.`,
            added.twice && `${added.twice} were there twice.`,
            added.private && `${added.private} are left out, because they seem to hold a key, a password, an e-mail address or a number of a person.`,
            'Names of people aren\'t found by this check, so read the file yourself.'].filter(Boolean).join(' ');
    }

    const LEFT_OUT = { private: 'seem to hold a key, a password or a number of a person', twice: 'ask the same as a newer one', long: 'are too long', one_person: 'are more than 100 of one person' };
    /** What became of the answers of the experts. */
    function keptExperts(added) {
        return [`${plural(added.good, 'answer')} can be learned from.`,
            `${plural(added.kept_back, 'question')} ${added.kept_back === 1 ? 'is' : 'are'} kept back to ask the new model.`,
            ...Object.entries(added.left_out).map(([why, n]) => `Left out: ${n} that ${LEFT_OUT[why]}.`)].join(' ');
    }

    function panel({ call }) {
        let has = null;
        let waiting = null; // the timer, while the server is waited for
        let until = 0; // when the waiting ends
        let asking = ''; // what somebody is asked about: 'remove', 'file <id>', 'training <name>'
        let seen = null; // the result that was shown already
        const top = h('div', { class: 'backups-inside' });
        const status = h('p', { class: 'connections-status', role: 'status' });
        const files = h('div', {});
        const list = h('div', {});
        const end = h('div', {});
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };

        // ── What is sent ────────────────────────────────────────────────────
        async function send(method, path, body, done) {
            asking = '';
            until = Date.now() + LOOK_FOR;
            const r = await call(method, `/training${path}`, body);
            say(r.ok ? done(r.data) : `Not done: ${failure(r)}`, !r.ok);
            if (r.ok) take(r.data); else await load();
            return r.ok;
        }
        const order = (body) => send('POST', '/orders', body, () => '');
        const takeBack = () => send('DELETE', '/orders', undefined, () => 'Taken back.');

        /** Something that can't be undone asks first. */
        function sure(key, question, about, yes, act) {
            const no = () => { asking = ''; show(); };
            return [h('span', {}, h('strong', {}, question), h('small', {}, about)),
                h('span', { class: 'connections-buttons' }, button('Keep it', no), button(yes, act, 'danger'))];
        }
        function askFirst(key) {
            asking = key;
            show();
            [...box.querySelectorAll('button')].find((b) => b.textContent === 'Keep it').focus();
        }

        // ── 1. The examples ─────────────────────────────────────────────────
        const pick = h('input', { type: 'file', accept: '.jsonl,.json,.txt', 'aria-label': 'A file of examples', change: () => pick.files[0] && addFile(pick.files[0]) });
        const pasted = h('textarea', { rows: 5, 'aria-label': 'Examples, one in each line', placeholder: EXAMPLE });
        const pastedName = h('input', { type: 'text', maxlength: 100, 'aria-label': 'A name for these examples', placeholder: 'For example: Answers of the help desk' });
        // Asked first, and nothing is chosen: a model can repeat its examples.
        const EVERYBODY = '*';
        const whose = h('select', { required: '', change: () => { pick.disabled = !whose.value; } });
        pick.disabled = true;
        const adder = h('div', {},
            explained('Who may use a model that learns from it?', 'A model can repeat what it has learned, to everybody who uses it. So choose people who may all know everything in this file. The Coordinator lets nobody else ask the model. It can\'t be changed afterwards.', whose),
            h('label', { class: 'connections-field' }, h('span', {}, 'Add a file'), pick),
            h('details', {}, h('summary', {}, 'What a file looks like, or write some here'),
                h('p', { class: 'connections-hint' }, 'One example in each line, question and answer together:'), h('code', {}, EXAMPLE),
                h('form', { class: 'connections-form', submit: (e) => { e.preventDefault(); addText(); } },
                    h('label', { class: 'connections-field' }, h('span', {}, 'Name'), pastedName), h('label', { class: 'connections-field' }, h('span', {}, 'Examples'), pasted),
                    h('div', { class: 'connections-buttons' }, h('button', { type: 'submit', class: 'btn btn-secondary' }, 'Add these')))));

        const add = (name, text) => send('POST', '/examples', { name, text, workspace_id: whose.value === EVERYBODY ? null : whose.value }, (data) => kept(data.added));
        async function addFile(file) {
            if (file.size > MAX_FILE) say(`Not done: a file can have ${MAX_FILE / 1024 / 1024} MB at most. Divide it.`, true);
            else await add(file.name.slice(0, 100), await file.text());
            pick.value = ''; // so that the same file can be chosen again
        }
        async function addText() {
            if (!whose.reportValidity()) return;
            if (await add(pastedName.value.trim(), pasted.value)) pasted.value = pastedName.value = '';
        }

        /** Who may use what learns from a file. */
        function whoseIs(id) {
            if (!id) return 'for everybody';
            const found = has.workspaces.find((w) => w.workspace_id === id);
            return found ? `only for ${found.name}` : 'only for one workspace';
        }

        function fileRow(f, may) {
            const key = `file ${f.id}`;
            if (asking === key) return h('li', { class: 'connections-row' }, sure(key, `Delete ${f.name}?`, f.experts ? 'The answers of your experts stay.' : 'Trainings that used it keep what they learned until you delete them too.', 'Delete it', () => send('DELETE', `/examples/${f.id}`, undefined, () => `${f.name} is deleted.`)));
            const left = [f.private && `${f.private} left out as private`, f.twice && `${f.twice} were there twice`].filter(Boolean);
            return h('li', { class: 'connections-row' },
                h('span', {}, h('strong', {}, f.name), h('small', {}, [plural(f.good, 'example'), f.experts && 'from your experts', whoseIs(f.workspace_id), ...left, `added by ${f.added_by}`].filter(Boolean).join(' · '))),
                may && button('Delete', () => askFirst(key)));
        }

        // ── The answers of the experts ──────────────────────────────────────
        // src/core/learning.py. Built once, as the form below.
        const workspace = h('select', { required: '' });
        const setName = h('input', { type: 'text', maxlength: 100, required: '', value: 'Answers of our experts' });
        const agreed = h('input', { type: 'checkbox', required: '' });
        const expertsForm = h('form', { class: 'connections-form', submit: (e) => { e.preventDefault(); addExperts(); } },
            explained('Which workspace?', 'One workspace in one file. The number is how many answers may be learned from: an expert approved or wrote them, and who asked allows it.', workspace),
            explained('What should the file be called?', 'For you, to find it again.', setName),
            h('label', { class: 'backups-tick' }, agreed, h('span', {}, 'Everybody in this workspace may know these answers. ', h('small', {}, 'The new model can repeat what it has learned. Only people of this workspace can ask it.'))),
            h('div', { class: 'connections-buttons' }, h('button', { type: 'submit', class: 'btn btn-secondary' }, 'Make examples of them')));
        const expertsHint = h('p', { class: 'connections-hint' });
        const experts = h('details', {}, h('summary', {}, 'From the answers of your experts'), expertsHint, expertsForm);
        adder.append(experts);

        async function addExperts() {
            const body = { workspace_id: workspace.value, name: setName.value.trim(), agreed: agreed.checked };
            if (await send('POST', '/experts', body, (data) => keptExperts(data.added))) agreed.checked = false;
        }
        async function loadExperts() {
            const r = await call('GET', '/training/experts');
            experts.hidden = !r.ok;
            if (!r.ok) return;
            const { on, workspaces } = r.data;
            expertsForm.hidden = !workspaces.length;
            expertsHint.textContent = !on ? 'This is turned off. Turn it on under Settings: “A model of your own can learn from the answers of your experts”.'
                : workspaces.length ? 'Only answers where who asked said yes to it and nobody objects. Some questions are kept back, to ask the new model what it hasn\'t seen. What somebody takes back later is left out by itself.'
                    : 'There are none yet. Who asks an expert can allow it there, with “The organisation may use this to train its own AI”.';
            options(workspace, workspaces.map((w) => [w.workspace_id, `${w.name} (${plural(w.answers, 'answer')})`]));
        }

        // ── 2. A new training ───────────────────────────────────────────────
        // Built once, so that looking again takes nothing away from who is typing.
        const name = h('input', { type: 'text', maxlength: 63, pattern: '[a-z0-9][a-z0-9._\\-]*', required: '', title: 'Small letters, digits, dots, - and _', input: () => { name.dataset.own = 'yes'; } });
        const file = h('select', { required: '', change: () => about() });
        const model = h('select', { required: '', change: () => about() });
        const place = h('p', { class: 'connections-hint', 'aria-live': 'polite' });
        const room = h('input', { type: 'checkbox', change: () => about() });
        const makeRoom = h('label', { class: 'backups-tick', hidden: '' }, room, h('span', {}, 'The model that answers people may stop until the training ends. ', h('small', {}, 'Until then this server doesn\'t answer. It starts again by itself, also when the training fails.')));
        const numbers = SETTINGS.map(([key, label, value, hint, limits]) => [key, h('input', { type: 'number', value, ...limits }), label, hint]);
        const go = h('button', { type: 'submit', class: 'btn btn-primary' }, 'Start the training');
        const form = h('form', { class: 'connections-form', submit: (e) => { e.preventDefault(); start(); } },
            explained('What should it be called?', 'The name of the new model. People see it when they choose a model. Small letters, digits, dots, - and _.', name),
            explained('Which examples?', 'The file that it learns from. Read it first: a model can repeat what it has learned, also names of people.', file),
            explained('Which model learns from them?', 'A larger model answers better, and needs more graphics memory and time. The model itself isn\'t changed: you get a new one, and can go back at any time. The licence says what the new one may be used for.', model),
            place, makeRoom,
            h('details', {}, h('summary', {}, 'More settings'), h('p', { class: 'connections-hint' }, 'They are right most of the time.'),
                numbers.map(([, input, label, hint]) => explained(label, hint, input))),
            h('div', { class: 'connections-buttons' }, go));
        const maker = h('div', {}, h('h4', {}, '2. Train'), form);

        /** Where the chosen model would be trained, and what that needs. */
        function about() {
            const chosen = has.report.models.find((m) => m.id === model.value);
            const found = where(has.report, chosen);
            const more = chosen.here ? '' : ` It is downloaded first: ${size(chosen.bytes)}.`;
            place.textContent = `${found.on ? 'Automatic: ' : ''}${found.text}${found.on ? more : ''}`;
            place.classList.toggle('failed', !found.on);
            makeRoom.hidden = found.on !== 'room';
            go.disabled = !found.on || !file.value || (found.on === 'room' && !room.checked) || Boolean(has.asked || has.report.work);
            return found.on;
        }

        function start() {
            const on = about();
            if (go.disabled) return;
            const body = { what: 'start', name: name.value, model: model.value, examples: file.value };
            // Only what somebody changed; the server knows the rest.
            numbers.forEach(([key, input], i) => { if (input.value !== '' && Number(input.value) !== SETTINGS[i][2]) body[key] = Number(input.value); });
            if (on === 'processor') body.on_processor = true;
            if (on === 'room') body.stop_model = true;
            delete name.dataset.own;
            order(body);
        }

        /** Fills a list, and keeps what was chosen. */
        function options(select, entries) {
            const before = select.value;
            const same = entries.length === select.options.length && entries.every(([value, text], i) => select.options[i].value === value && select.options[i].text === text);
            if (same) return;
            select.replaceChildren(...entries.map(([value, text]) => h('option', { value }, text)));
            if (entries.some(([value]) => value === before)) select.value = before;
        }

        // ── 3. The trainings ────────────────────────────────────────────────
        function going(t) {
            const p = t.phase === 'trains' && t.progress;
            const part = p ? Math.floor((100 * p.step) / p.steps) : null;
            return [h('progress', { max: 100, value: part, 'aria-label': part === null ? t.name : `${t.name}: ${part} %` }),
                h('small', {}, p ? [`Step ${p.step} of at most ${p.steps}`, soon(p.seconds_left)].filter(Boolean).join(' · ') : PHASES[t.phase])];
        }

        /** The record of a model: for whoever has to show later how it was made. */
        const record = { of: '', text: '' };
        async function showRecord(name) {
            const again = record.of === name;
            Object.assign(record, { of: '', text: '' });
            if (!again) {
                const r = await call('GET', `/training/records/${name}`);
                if (!r.ok) return say(`The record can't be read: ${failure(r)}`, true);
                Object.assign(record, { of: name, text: r.data.markdown });
            }
            show();
        }
        function recordOf(name) {
            const copied = h('span', { role: 'status' });
            return h('div', { class: 'training-record' },
                h('pre', { tabindex: 0, 'aria-label': `Record of ${name}` }, record.text),
                h('div', { class: 'keys-buttons' }, button('Copy the record', async () => {
                    try {
                        await navigator.clipboard.writeText(record.text);
                        copied.textContent = 'Copied. Keep it with your other records.';
                    } catch { copied.textContent = 'Not copied. Select the text instead.'; }
                }), copied));
        }

        const MARKS = { runs: '⏳', complete: '✅', stopped: '⏸️ Stopped:', failed: '⚠️ Not complete:' };
        function trainingRow(t, may) {
            const key = `training ${t.name}`;
            if (asking === key) return h('li', { class: 'connections-row' }, sure(key, `Delete ${t.name}?`, `Its examples and its result go with it.${t.offered ? ' The copy among the models stays; delete it there.' : ''}`, 'Delete it', () => order({ what: 'delete', name: t.name })));
            const known = has.report.models.find((m) => m.id === t.model);
            const room_ = known && where(has.report, known).on === 'room';
            const back = has.learned[t.name];
            const buttons = {
                runs: [tipped('Keeps what it has learned so far. It can go on later.', button('Stop', () => order({ what: 'stop' })))],
                complete: [!t.offered && tipped('Copies it to the other models of the server, for this server and for a cluster of several computers. Nobody gets it before you choose it there.', button('Put it among the models', () => order({ what: 'offer', name: t.name }), 'primary')),
                    !t.folder && tipped('Makes the folder that NVIDIA Dynamo, vLLM and SGLang load. It is three to four times as large. Only for a data centre that uses them.', button('For a data centre', () => order({ what: 'folder', name: t.name })))],
                stopped: [tipped('From the last point that was saved, not from the beginning.', button('Go on', () => order({ what: 'go_on', name: t.name, ...(room_ ? { stop_model: true } : {}) }), 'primary'))],
            };
            const learned = t.name in has.learned;
            const c = has.comparisons[t.name];
            if (learned && !(c && c.verdict === 'better')) { // the Coordinator refuses the others
                buttons.complete = [(!c || c.state === 'failed') && tipped('The new model and the one in use get the questions that were kept back. The experts who answered them say which answers are better, without knowing which model wrote them.', button('Compare it with the model in use', () => order({ what: 'ask', name: t.name }), 'primary'))];
            }
            if (back) buttons.complete = buttons.stopped = null; // the Coordinator refuses it too
            buttons.failed = buttons.stopped;
            return h('li', { class: 'connections-row' },
                h('span', {}, h('strong', {}, `${MARKS[t.state]} ${t.name}`),
                    h('small', {}, [(known || { name: t.model }).name, plural(t.examples, 'example'), t.bytes > 0 && size(t.bytes)].filter(Boolean).join(' · ')),
                    t.state === 'runs' && going(t),
                    t.progress && t.progress.too_long > 0 && h('small', {}, `${plural(t.progress.too_long, 'example')} left out, because of the longest length that you allowed.`),
                    t.why && h('small', { class: 'failed' }, t.why),
                    back > 0 && h('small', { class: 'failed' }, `${plural(back, 'answer')} that it learned from may not be used any more. Train a new one without ${back === 1 ? 'it' : 'them'}, and delete this one${t.offered ? ', also among the models' : ''}.`),
                    learned && t.state === 'complete' && !back && h('small', {}, compared(c)),
                    learned && h('small', {}, 'It learned from your experts, so only people of their workspace can ask it.'),
                    t.offered && h('small', {}, 'Among the models of the server. Ask it and the old one questions that weren\'t among the examples, before people get it.'),
                    t.folder && h('small', {}, `As a folder for NVIDIA Dynamo, vLLM and SGLang: ${t.name}, in the folder of the models.`),
                    room_ && ['stopped', 'failed'].includes(t.state) && h('small', {}, 'When it goes on, the model that answers people stops until the end.')),
                h('span', { class: 'connections-buttons' },
                    may && buttons[t.state],
                    tipped('What it was made from, what was kept out, who decided what, how it compares, and what your organisation has to answer itself. For your data protection officer or an audit.', button(record.of === t.name ? 'Hide the record' : 'Record', () => showRecord(t.name))),
                    may && t.state !== 'runs' && button('Delete', () => askFirst(key))),
                record.of === t.name && recordOf(t.name));
        }

        // ── The page ────────────────────────────────────────────────────────
        function offer(report, may) {
            return h('div', {}, h('p', {}, 'Training is optional, and isn\'t on this server. You can add it at any time, and remove it again.'),
                h('p', { class: 'connections-hint' }, `It downloads about ${report.download_gb} GB and keeps ${report.kept_gb} GB on the disk. That takes 10 to 30 minutes, and people can go on working.`),
                report.why_not ? h('p', { class: 'connections-look' }, `This server can't train: ${report.why_not}`) : may && button('Add training', () => order({ what: 'install' }), 'primary'));
        }

        function show() {
            const { report, asked } = has;
            const may = has.may_change && !asked;
            top.replaceChildren();
            if (!has.server || has.silent) top.append(h('p', { class: 'connections-look' }, `⚠️ The server ${has.server ? 'doesn\'t say anything about training any more' : 'hasn\'t said yet whether it can train'}. It does so within a minute after an installation or an update. If it doesn't, look at the server: “systemctl status nettrades-training-console.timer”.`));
            for (const part of [files, maker, list, end]) part.hidden = !has.server || !report.installed;
            if (!has.server) return;
            if (asked) top.append(h('div', { class: 'connections-row' }, h('span', {}, `⏳ ${DOING[asked.what]}${asked.name ? ` ${asked.name}` : ''}. Asked for by ${asked.by}. The server comes for it within a minute.`), has.may_change && button('Take it back', takeBack)));
            const adds = report.work && report.work.what !== 'train';
            if (adds) {
                top.append(h('div', { class: 'connections-row' }, h('span', {}, h('strong', {}, `⏳ ${WORKS[report.work.what][0]}`), h('progress', { 'aria-label': WORKS[report.work.what][0] }), h('small', {}, WORKS[report.work.what][1])),
                    may && report.work.what !== 'uninstall' && button('Stop', () => order({ what: 'stop' }))));
            }
            if (report.failed) top.append(h('p', { class: 'failed' }, `${WORKS[report.failed.what][2]}: ${report.failed.why}`));
            if (report.stopped.length) top.append(h('p', { class: 'connections-look' }, '⚠️ The model that answers people is stopped while the training runs. It starts again by itself.'));
            if (!report.installed) {
                if (!adds && !(asked && asked.what === 'install')) top.append(offer(report, may));
                return;
            }
            const free = may && !report.work; // one thing at a time
            files.replaceChildren(h('h4', {}, '1. Examples'),
                has.examples.length ? h('ul', { class: 'connections-list' }, has.examples.map((f) => fileRow(f, may))) : h('p', { class: 'connections-hint' }, 'None yet. Some hundreds of good ones are better than thousands that nobody read.'),
                adder);
            adder.hidden = !has.may_change;
            maker.hidden = !has.may_change;
            options(whose, [['', 'Choose …'], ...has.workspaces.map((w) => [w.workspace_id, `Only people in ${w.name}`]), [EVERYBODY, 'Everybody in the organisation']]);
            options(file, has.examples.map((f) => [f.id, `${f.name} (${plural(f.good, 'example')})`]));
            options(model, report.models.map((m) => [m.id, `${m.name} (${m.licence})`]));
            if (!name.dataset.own) name.value = freeName(report.trainings, has.learned);
            if (!model.dataset.shown) { // the largest that this server can do
                model.dataset.shown = 'yes';
                const best = report.models.filter((m) => where(report, m).on).sort((a, b) => b.card_gb - a.card_gb)[0];
                if (best) model.value = best.id;
            }
            about();
            list.replaceChildren(h('h4', {}, '3. Trainings'),
                report.trainings.length ? h('ul', { class: 'connections-list' }, report.trainings.map((t) => trainingRow(t, may && (free || t.state === 'runs')))) : h('p', { class: 'connections-hint' }, 'None yet.'));
            end.replaceChildren(...(!free ? [] : asking === 'remove'
                ? [h('div', { class: 'connections-row' }, sure('remove', 'Remove training from this server?', `That frees ${report.kept_gb} GB. Examples, trainings and models stay, and you can add it again.`, 'Remove it', () => order({ what: 'uninstall' })))]
                : [button('Remove training from this server', () => askFirst('remove'))]));
        }

        function take(data) {
            clearTimeout(waiting);
            has = data;
            const id = data.result ? data.result.id : '';
            const news = seen !== null && id !== seen && data.result ? said(data.result) : null;
            seen = id;
            if (news) say(...news);
            show();
            const busy = data.asked || !data.server || data.report.work;
            if (busy && Date.now() < until) waiting = setTimeout(() => { if (box.offsetParent) load(); }, LOOK_AGAIN);
        }

        async function load() {
            const r = await call('GET', '/training');
            if (r.ok) take(r.data);
            else top.replaceChildren(h('p', { class: 'failed' }, failure(r)));
        }

        async function refresh() {
            until = Date.now() + LOOK_FOR;
            asking = '';
            say('');
            await Promise.all([load(), loadExperts()]);
        }

        for (const part of [files, maker, list, end]) part.hidden = true;
        const box = h('section', { class: 'connections-admin models-admin training-admin card' },
            h('h3', {}, 'Train a model with your own examples'),
            h('p', { class: 'connections-hint' }, 'A model can learn how your organisation answers: its tone, its form, its usual wording. For facts, use documents and the answers of your experts instead: they can be changed at any time, and the answer says where it is from. Everything stays on your own computers.'),
            top, status, files, maker, list, end);
        box.refresh = refresh;
        return box;
    }

    const api = { MAX_FILE, SETTINGS, compared, freeName, kept, keptExperts, panel, said, soon, where };
    root.TrainingAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
