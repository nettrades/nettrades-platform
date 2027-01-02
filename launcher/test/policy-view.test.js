'use strict';
// #184: the Launcher shows the API formats this NODE serves and its
// operational mode, and lets the person change their local settings. For an
// enrolled NODE the organisation's values are a ceiling: what it switched
// off is greyed out with "Set by your organisation", and nothing looser can
// be chosen.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { policyView, formatsBody, validBody, FORMATS, chatsView, chatRule, unloadView, awakeView } = require('../policy-view');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const ok = (data) => ({ success: true, data });

const standalone = ok({
    operational_mode: 'sovereign', enrolled: false, mode_lapsed: false,
    api_formats: { chat_completions: true, responses: false, messages: true },
    local: { api_formats: { chat_completions: true, responses: false, messages: true } },
});

const enrolled = ok({
    operational_mode: 'hybrid', enrolled: true, mode_lapsed: false,
    api_formats: { chat_completions: true, responses: false, messages: false },
    local: {},
    organisation: { operational_mode: 'hybrid', api_formats: { chat_completions: true, responses: true, messages: false } },
});

test('the three formats, with their names', () => {
    assert.deepStrictEqual(FORMATS.map((f) => f.key), ['chat_completions', 'responses', 'messages']);
    assert.match(FORMATS[0].label, /OpenAI Chat Completions/);
    assert.match(FORMATS[1].label, /OpenAI Responses/);
    assert.match(FORMATS[2].label, /Anthropic Messages/);
});

test('a NODE on its own: every value can be chosen, nothing is locked', () => {
    const v = policyView(standalone);
    assert.strictEqual(v.ok, true);
    assert.strictEqual(v.enrolled, false);
    assert.deepStrictEqual(v.formats.map((f) => [f.key, f.on, f.locked]), [
        ['chat_completions', true, false], ['responses', false, false], ['messages', true, false],
    ]);
    assert.ok(v.modes.every((m) => !m.disabled));
    assert.strictEqual(v.mode.label, '🔴 100% Sovereign AI');
});

test('an enrolled NODE: what the organisation switched off is locked and says so', () => {
    const v = policyView(enrolled);
    const byKey = Object.fromEntries(v.formats.map((f) => [f.key, f]));
    assert.strictEqual(byKey.messages.locked, true);
    assert.match(byKey.messages.note, /Set by your organisation/);
    assert.strictEqual(byKey.responses.locked, false);
    // Responses is allowed by the organisation but off in force: not locked.
    assert.strictEqual(byKey.responses.on, false);
    // Modes looser than the organisation's are disabled.
    const modes = Object.fromEntries(v.modes.map((m) => [m.value, m]));
    assert.strictEqual(modes.cloud.disabled, true);
    assert.match(modes.cloud.label, /Set by your organisation/);
    assert.strictEqual(modes.hybrid.disabled, false);
    assert.strictEqual(modes[''].label, 'Follow the organisation');
    assert.strictEqual(v.selectedMode, '');
});

test('a lapsed mode is explained', () => {
    const r = ok({ ...enrolled.data, operational_mode: 'sovereign', mode_lapsed: true });
    assert.match(policyView(r).mode.detail, /hasn't heard from its Coordinator/);
});

test('anything unclear is shown as sovereign, with an error', () => {
    for (const r of [null, { success: false, error: 'down' }, ok(null), ok({ operational_mode: 'turbo', api_formats: {} })]) {
        const v = policyView(r);
        assert.strictEqual(v.mode.value, 'sovereign');
        if (!r || r.success !== true || !r.data) assert.strictEqual(v.ok, false);
    }
});

test('the body sent: locked formats are left out, so the organisation decides them', () => {
    // PUT /v1/policy is a merge patch: a format left out keeps its value,
    // and sending a locked format as on would be refused (409) because it
    // loosens the organisation's policy. The mode is never part of it: it is
    // changed on its own, and a value read earlier must not come back.
    const v = policyView(enrolled);
    const body = formatsBody(v, { chat_completions: true, responses: false, messages: false });
    assert.deepStrictEqual(body, { api_formats: { chat_completions: true, responses: false } });
    assert.strictEqual(validBody(body), true);
});

test('the body for a NODE on its own is what was chosen', () => {
    const chosen = { chat_completions: true, responses: true, messages: false };
    assert.deepStrictEqual(formatsBody(policyView(standalone), chosen), { api_formats: chosen });
});

test('bad choices give null', () => {
    const v = policyView(standalone);
    assert.strictEqual(formatsBody(v, {}), null);
    assert.strictEqual(formatsBody(v, { chat_completions: 'yes', responses: true, messages: true }), null);
    assert.strictEqual(formatsBody(v, null), null);
    assert.strictEqual(formatsBody(null, { chat_completions: true }), null);
});

test("the mode of the organisation, for the three buttons (mode-switch.js)", () => {
    assert.strictEqual(policyView(enrolled).organisationMode, 'hybrid');
    assert.strictEqual(policyView(standalone).organisationMode, null);
});

test('wired through the daemon client, preload, main and the page', () => {
    assert.match(read('node-daemon.js'), /policyGet\(\)\s*{\s*return this\._r\('GET', '\/v1\/policy'\)/);
    assert.match(read('node-daemon.js'), /policySet\(body\)\s*{\s*return this\._r\('PUT', '\/v1\/policy', body\)/);
    const pre = read('preload.js');
    assert.ok(require('./page-source').offers('nodePolicyGet', 'node-policy-get'));
    assert.ok(require('./page-source').offers('nodePolicySet', 'node-policy-set'));
    const main = require('./page-source').mainSource();
    assert.match(main, /registerSafe\('node-policy-get'/);
    // The body is checked again in the main process before it is sent, and
    // it can't change the mode there: mode-control.js asks before a looser one.
    assert.match(main, /registerSafe\('node-policy-set'[\s\S]{0,120}!policyView\.validBody\(body\) \|\| 'operational_mode' in body/);
    const html = read('index.html');
    assert.match(html, /<script src="policy-view.js"><\/script>/);
    assert.ok(JSON.parse(read('package.json')).build.files.includes('policy-view.js'));
    const page = require('./page-source').pageSource();
    assert.match(page, /PolicyView\.formatsBody\(v, /);
    assert.match(page, /if \(!v\.ok\) \{ fill\(list, h\('p', \{ class: 'bad-text' \}/);
});

test('validBody accepts only the settings shape', () => {
    assert.strictEqual(validBody({}), true);
    assert.strictEqual(validBody({ operational_mode: 'cloud' }), true);
    // null removes the local limit (follow the organisation).
    assert.strictEqual(validBody({ operational_mode: null }), true);
    assert.strictEqual(validBody({ api_formats: null }), true);
    assert.strictEqual(validBody({ api_formats: { chat_completions: true, responses: false, messages: false } }), true);
    // A merge patch may name only some formats.
    assert.strictEqual(validBody({ api_formats: { chat_completions: true } }), true);
    assert.strictEqual(validBody({ api_formats: {} }), true);
    for (const days of [null, 0, 30, 36500]) assert.strictEqual(validBody({ chat_delete_days: days }), true);
    for (const minutes of [null, 0, 5, 60, 1440]) assert.strictEqual(validBody({ unload_after_minutes: minutes }), true);
    for (const on of [true, false, null]) assert.strictEqual(validBody({ stay_awake: on }), true);
    for (const minutes of [null, 5, 15, 120]) assert.strictEqual(validBody({ away_after_minutes: minutes }), true);
    for (const minutes of [0, 4, 121, 7.5, '15']) assert.strictEqual(validBody({ away_after_minutes: minutes }), false, String(minutes));
    for (const limit of [null, 60, 72, 85]) assert.strictEqual(validBody({ temperature_limit: limit }), true);
    for (const limit of [0, 59, 86, 70.5, '70', true]) assert.strictEqual(validBody({ temperature_limit: limit }), false, String(limit));
    for (const on of ['yes', 1, {}]) assert.strictEqual(validBody({ stay_awake: on }), false, JSON.stringify(on));
    for (const minutes of [-1, 1, 4, 5.5, 1441, '60', true]) assert.strictEqual(validBody({ unload_after_minutes: minutes }), false, String(minutes));
    for (const b of [null, [], { operational_mode: 'turbo' }, { operational_mode: 3 }, { extra: 1 },
        { api_formats: { chat_completions: 1, responses: false, messages: false } },
        { chat_delete_days: -1 }, { chat_delete_days: 1.5 }, { chat_delete_days: '30' }, { chat_delete_days: 36501 },
        { api_formats: { other: true } }, { api_formats: { responses: null } }, { api_formats: [] }, { api_formats: true }]) {
        assert.strictEqual(validBody(b), false, JSON.stringify(b));
    }
});

test('how long a model stays loaded: the choices, and a value of its own', () => {
    const view = (minutes) => unloadView(ok({ unload_after_minutes: minutes }));
    assert.deepStrictEqual([view(60).ok, view(60).minutes, view(60).times.length], [true, 60, 5]);
    assert.strictEqual(view(0).minutes, 0);
    assert.deepStrictEqual(view(45).times.at(-1), [45, '45 minutes']);
    for (const r of [null, { success: false, error: 'down' }, ok({}), ok({ unload_after_minutes: 3 }), ok({ unload_after_minutes: '60' })]) {
        assert.deepStrictEqual([unloadView(r).ok, unloadView(r).minutes], [false, null]);
    }
});

test('after how long nobody is at the computer', () => {
    const { awayView } = require('../policy-view');
    const view = (minutes) => awayView(ok({ away_after_minutes: minutes }));
    assert.deepStrictEqual([view(15).ok, view(15).minutes, view(15).times.length], [true, 15, 5]);
    assert.deepStrictEqual(view(45).times.map(([n]) => n), [5, 15, 30, 45, 60, 120]);
    for (const r of [null, { success: false }, ok({}), ok({ away_after_minutes: 1 })]) assert.deepStrictEqual([awayView(r).ok, awayView(r).minutes], [false, null]);
});

test('how hot the graphics card may get, and what is said while it is too hot', () => {
    const { heatView, heatText, othersView } = require('../policy-view');
    const view = (limit) => heatView(ok({ temperature_limit: limit }));
    assert.deepStrictEqual([view(85).ok, view(85).limit, view(85).limits.length, view(85).limits.at(-1)], [true, 85, 6, [85, '85 °C']]);
    assert.deepStrictEqual(view(72).limits.map(([n]) => n), [60, 65, 70, 72, 75, 80, 85]);
    for (const r of [null, { success: false, error: 'down' }, ok({}), ok({ temperature_limit: 90 }), ok({ temperature_limit: '85' })]) {
        assert.deepStrictEqual([heatView(r).ok, heatView(r).limit], [false, null]);
    }
    assert.match(heatText({ too_hot: { degrees: 87, limit: 85 } }), /is at 87 °C, and the limit is 85 °C\. .* at 75 °C\./);
    for (const none of [null, {}, { too_hot: null }, { too_hot: { degrees: 'x', limit: 85 } }]) assert.strictEqual(heatText(none), '');
    const busy = { coordinator: { answers: true }, answers_others: { state: 'busy' } };
    assert.match(othersView(ok({ answer_others: true }), { ...busy, too_hot: { degrees: 87, limit: 85 } }).says, /too hot/);
    assert.match(othersView(ok({ answer_others: true }), busy).says, /You use the model/);
});

test('whether the computer stays awake: nothing is shown as chosen when the NODE doesn\'t say', () => {
    assert.deepStrictEqual(awakeView(ok({ stay_awake: true })), { ok: true, on: true });
    assert.deepStrictEqual(awakeView(ok({ stay_awake: false })), { ok: true, on: false });
    for (const r of [null, { success: false, error: 'down' }, ok({}), ok({ stay_awake: 'yes' })]) assert.deepStrictEqual(awakeView(r), { ok: false, on: null });
});

// ─── The chats saved on this computer (#644) ───
const answer = (chats, theirs) => ({ success: true, data: { chats, ...(theirs && { enrolled: true, organisation: { chats: theirs } }) } });
const rule = (more) => ({ keep_days: 0, delete_days: 0, people_delete: 'yes', unrecorded: false, hold: false, ...more });

test('who decides how long chats are kept', () => {
    assert.deepStrictEqual(chatsView(answer({ delete_days: 30, set_by_organisation: false, unsaved_allowed: true })),
        { ok: true, days: 30, locked: false, rule: '', unsaved: true });
    const theirs = chatsView(answer({ delete_days: 0, set_by_organisation: true, unsaved_allowed: false }, rule({ keep_days: 365, people_delete: 'no' })));
    assert.deepStrictEqual(theirs, { ok: true, days: 0, locked: true, unsaved: false, rule: "Chats are kept for at least 1 year. You can't delete them." });
    // Without an answer nothing is offered that may not be allowed.
    for (const r of [undefined, { success: false }, answer(undefined), { success: true, data: [] }]) {
        assert.deepStrictEqual(chatsView(r), { ok: false, days: 0, locked: false, rule: '', unsaved: false });
    }
});

test("the organisation's rule for chats, in words", () => {
    const said = (more) => chatRule(rule(more));
    assert.strictEqual(said({ delete_days: 90 }), 'Chats are deleted 90 days after the last message. You can delete them.');
    assert.strictEqual(said({ keep_days: 10 }), 'Chats are kept for at least 10 days. What you delete is removed after 10 days.');
    assert.strictEqual(said({ keep_days: 90, delete_days: 30, people_delete: 'list' }),
        'Chats are kept for at least 90 days. They are deleted 90 days after the last message. You can take them off your list; your organisation keeps them.');
    assert.match(said({ hold: true, delete_days: 1 }), /^No chat is removed at present\./);
    for (const unknown of [null, {}, rule({ people_delete: 'sometimes' })]) assert.match(chatRule(unknown), /isn't known now/);
});

test('a pause: for how long, and what is said about it', () => {
    const { PAUSES, pauseUntil, pauseText } = require('../policy-view');
    const now = new Date(2026, 11, 31, 22, 30);
    assert.strictEqual(pauseUntil('hour', now), new Date(2026, 11, 31, 23, 30).toISOString());
    assert.strictEqual(pauseUntil('tomorrow', now), new Date(2027, 0, 1, 6).toISOString());
    assert.strictEqual(pauseUntil(null, now), null);
    for (const [which] of PAUSES) {
        assert.strictEqual(validBody({ paused_until: pauseUntil(which, now) }), true, which);
        assert.match(pauseText(pauseUntil(which, now), now), /^until /, which);
    }
    assert.match(pauseText(pauseUntil('tomorrow', now), now), /^until \S+, .*6/);
    assert.strictEqual(pauseText('resumed', now), 'until you continue');
    for (const none of ['', undefined, null, 'soon', now.toISOString()]) assert.strictEqual(pauseText(none, now), '', String(none));
    assert.strictEqual(validBody({ paused_until: null }), true);
    for (const bad of ['tomorrow', 60, true, '2026-12-31', '2026-99-99T00:00:00Z']) assert.strictEqual(validBody({ paused_until: bad }), false, String(bad));
});

test('whether this computer answers for others, and what it does now (#611)', () => {
    const { othersView } = require('../policy-view');
    const said = (state, more = {}) => othersView(ok({ answer_others: true }), { coordinator: { answers: true }, answers_others: { state, answered: 0, ...more } });
    assert.deepStrictEqual(said('waiting', { answered: 3 }), { on: true, allowed: true, says: 'It is ready for a question. Answered since the NODE started: 3.' });
    for (const state of ['refused', 'no_model', 'not_ours', 'busy', 'waiting', 'answering', 'no_contact']) assert.match(said(state).says, /\.$/, state);
    assert.strictEqual(said('something new').says, '');
    // Several people at the same time (#944); one reads as before.
    assert.match(said('answering', { now: 3 }).says, /answering 3 people now/);
    assert.match(said('answering', { now: 1 }).says, /answering a question now/);
    const off = othersView(ok({ answer_others: true }), { coordinator: { answers: false }, answers_others: { state: 'off', answered: 0 } });
    assert.match(off.says, /administrator hasn't turned this on/);
    // A computer that belongs to no organisation, and a NODE that doesn't know it yet: no line.
    const keeps = (state) => othersView(ok({ answer_others: true }), { coordinator: { answers: true }, keeps_ready: state, answers_others: { state: 'waiting', answered: 2 } }).says;
    assert.match(keeps('ready'), /ready for a question\. Your administrator has this computer keep a model ready, when you use none\. Answered/);
    assert.doesNotMatch(keeps(''), /administrator/);
    for (const health of [undefined, {}, { answers_others: null }]) assert.strictEqual(othersView(ok({ answer_others: true }), health), null);
    for (const r of [null, { success: false }, ok({})]) assert.strictEqual(othersView(r, { answers_others: { state: 'off', answered: 0 } }), null);
    for (const on of [true, false, null]) assert.strictEqual(validBody({ answer_others: on }), true);
    for (const on of ['yes', 1, {}]) assert.strictEqual(validBody({ answer_others: on }), false, JSON.stringify(on));
});
