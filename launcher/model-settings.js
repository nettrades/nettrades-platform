// =============================================================================
// FILE: launcher/model-settings.js
// PURPOSE:
//   "Settings" of one model on this computer (#296), in its row on the Models
//   screen (models-view.js): how much of a conversation it sees at once,
//   whether it uses the graphics card, and how freely it writes. Everything
//   starts as "automatic", and can go back to it.
//
//   The NODE keeps the choices and says what is allowed
//   (nettrades-node/internal/modelset). They count for everybody who uses the
//   model on this computer, and from the next question on.
//
//   index.html loads this as a plain script (ModelSettings), the tests of its
//   lists with require.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    const AUTOMATIC = '';
    const number = (n) => n.toLocaleString('en-GB');

    /** The choices of a list, with the value in use when it isn't one of them. */
    function withCurrent(choices, current, words) {
        if (current === null || choices.some(([value]) => value === String(current))) return choices;
        return [...choices, [String(current), words(current)]];
    }

    /** The context lengths to choose: each twice as long as the one before, up to the model's own. */
    function contexts({ min, max }, current) {
        // A token is about three quarters of an English word.
        const words = (n) => `${number(n)} tokens, about ${number(Math.round((n * 0.75) / 1000) * 1000)} words`;
        const all = [];
        for (let n = min; n < max; n *= 2) all.push(n);
        all.push(max);
        const choices = [[AUTOMATIC, `Automatic: as much as fits, up to ${number(max)} tokens`], ...all.map((n) => [String(n), words(n)])];
        return withCurrent(choices, current, words);
    }

    function temperatures(current) {
        return withCurrent([
            [AUTOMATIC, 'Automatic: as the model\'s maker chose'],
            ['0', '0: always the most likely words, for facts and code'],
            ['0.3', '0.3: close to the facts'],
            ['0.7', '0.7: balanced'],
            ['1', '1: more varied, for ideas and stories'],
        ], current, String);
    }

    const CARD = [[AUTOMATIC, 'Automatic: as much of the model as fits'], ['off', 'Don\'t use it']];

    /** What the three lists say, as the NODE takes it. */
    const toSend = ({ context, card, temperature }) => ({
        context_length: context === AUTOMATIC ? null : Number(context),
        graphics_card: card,
        temperature: temperature === AUTOMATIC ? null : Number(temperature),
    });

    let forms = 0; // for the ids that join a label to its list

    function make(tag, className, ...inside) {
        const e = document.createElement(tag);
        if (className) e.className = className;
        e.append(...inside);
        return e;
    }

    /** One setting: its name, its list, and what it does. */
    function choice(name, options, current, hint) {
        const id = `model-setting-${forms += 1}`;
        const list = make('select');
        for (const [value, text] of options) list.add(new Option(text, value));
        list.value = current === null ? AUTOMATIC : String(current);
        const label = make('label', '', name);
        const about = make('p', 'models-hint', hint);
        list.id = id;
        label.htmlFor = id;
        about.id = `${id}-hint`;
        list.setAttribute('aria-describedby', about.id);
        return { line: make('div', 'model-setting', label, list, about), list };
    }

    /**
     * The settings of a model, in box.
     *   call(name, ...)  asks the main process: a promise of { success, error, data }
     *   saved()          after a change, a promise: the lists are read again
     *   close()          the person is done
     */
    async function open({ box, file, name, call, saved, close }) {
        const button = (text, kind, act) => {
            const b = make('button', `btn ${kind}`, text);
            b.type = 'button';
            b.addEventListener('click', act);
            return b;
        };
        const said = make('p', 'model-setting-said');
        said.setAttribute('role', 'status');
        box.replaceChildren(make('p', 'models-hint', 'Reading the settings…'));
        const r = await call('nodeModelSettings', file);
        if (!r.success) {
            said.textContent = `The settings can't be read: ${r.error || 'unknown error'}`;
            box.replaceChildren(said, make('div', 'model-actions', button('Close', 'btn-secondary', close)));
            return;
        }
        const { settings, context } = r.data;
        const length = choice('Context length', contexts(context, settings.context_length), settings.context_length,
            'How much of a conversation and its documents the model sees at once. Longer takes more memory. A length that you choose is never shortened, so a model can then be too large for this computer.');
        const card = choice('Graphics card', CARD, settings.graphics_card, 'Without it, its memory stays free for other programs, and answers are much slower.');
        const warmth = choice('Temperature', temperatures(settings.temperature), settings.temperature,
            'How freely the model writes. A chat or a program that names its own temperature keeps it.');
        const save = button('Save', 'btn-primary', async () => {
            save.disabled = true;
            said.textContent = '';
            const done = await call('nodeModelSettingsSave', file, toSend({ context: length.list.value, card: card.list.value, temperature: warmth.list.value }));
            save.disabled = false;
            if (!done.success) {
                said.textContent = `Not saved: ${done.error || 'unknown error'}`;
                return;
            }
            const now = await saved();
            said.textContent = [`Saved.${done.data.loaded ? ' The model starts again with this at the next question.' : ''}`,
                now && now.decision === 'refuse' ? now.message : ''].filter(Boolean).join(' ');
        });
        box.replaceChildren(
            make('p', 'model-settings-title', `Settings of ${name}`),
            length.line, card.line, warmth.line,
            make('p', 'models-hint', 'They count for everybody and every program that uses this model on this computer.'),
            make('div', 'model-actions', save, button('Close', 'btn-secondary', close)), said);
        length.list.focus();
    }

    const api = { contexts, temperatures, toSend, open };
    root.ModelSettings = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
