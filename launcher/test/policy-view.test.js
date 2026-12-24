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
const { policyView, settingsBody, FORMATS } = require('../policy-view');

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
    // loosens the organisation's policy.
    const v = policyView(enrolled);
    const body = settingsBody(v, { mode: '', formats: { chat_completions: true, responses: false, messages: false } });
    assert.deepStrictEqual(body, { operational_mode: null, api_formats: { chat_completions: true, responses: false } });
    const withMode = settingsBody(v, { mode: 'sovereign', formats: { chat_completions: false, responses: true, messages: false } });
    assert.deepStrictEqual(withMode, { operational_mode: 'sovereign', api_formats: { chat_completions: false, responses: true } });
    assert.strictEqual(Object.prototype.hasOwnProperty.call(withMode.api_formats, 'messages'), false);
});

test('the body for a NODE on its own is what was chosen', () => {
    const v = policyView(standalone);
    assert.deepStrictEqual(settingsBody(v, { mode: 'hybrid', formats: { chat_completions: true, responses: true, messages: false } }), {
        operational_mode: 'hybrid', api_formats: { chat_completions: true, responses: true, messages: false },
    });
});

test('bad choices give null', () => {
    const v = policyView(standalone);
    assert.strictEqual(settingsBody(v, { mode: 'turbo', formats: {} }), null);
    assert.strictEqual(settingsBody(v, { mode: 'sovereign', formats: { chat_completions: 'yes' } }), null);
    assert.strictEqual(settingsBody(v, null), null);
});

test('wired through the daemon client, preload, main and the page', () => {
    assert.match(read('node-daemon.js'), /policyGet\(\)\s*{\s*return this\._r\('GET', '\/v1\/policy'\)/);
    assert.match(read('node-daemon.js'), /policySet\(body\)\s*{\s*return this\._r\('PUT', '\/v1\/policy', body\)/);
    const pre = read('preload.js');
    assert.match(pre, /nodePolicyGet:\s*\(\)\s*=>\s*ipcRenderer\.invoke\('node-policy-get'\)/);
    assert.match(pre, /nodePolicySet:\s*\(body\)\s*=>\s*ipcRenderer\.invoke\('node-policy-set',\s*body\)/);
    const main = read('main.js');
    assert.match(main, /registerSafe\('node-policy-get'/);
    // The body is checked again in the main process before it is sent.
    assert.match(main, /registerSafe\('node-policy-set'[\s\S]{0,300}policyView\.validBody\(/);
    const html = read('index.html');
    assert.match(html, /<script src="policy-view.js"><\/script>[\s\S]*<script src="page.js"><\/script>/);
    assert.ok(JSON.parse(read('package.json')).build.files.includes('policy-view.js'));
    const page = read('page.js');
    assert.match(page, /function renderNodePolicySection\(/);
    const i = page.indexOf('function renderNodePolicySection(');
    const j = page.indexOf('// ─── end of the NODE policy', i);
    assert.ok(j > i, 'the section ends with its marker comment');
    const block = page.slice(i, j);
    // Messages are inserted as text, never as HTML.
    assert.doesNotMatch(block, /innerHTML/);
});

test('validBody accepts only the settings shape', () => {
    const { validBody } = require('../policy-view');
    assert.strictEqual(validBody({}), true);
    assert.strictEqual(validBody({ operational_mode: 'cloud' }), true);
    // null removes the local limit (follow the organisation).
    assert.strictEqual(validBody({ operational_mode: null }), true);
    assert.strictEqual(validBody({ api_formats: null }), true);
    assert.strictEqual(validBody({ api_formats: { chat_completions: true, responses: false, messages: false } }), true);
    // A merge patch may name only some formats.
    assert.strictEqual(validBody({ api_formats: { chat_completions: true } }), true);
    assert.strictEqual(validBody({ api_formats: {} }), true);
    for (const b of [null, [], { operational_mode: 'turbo' }, { operational_mode: 3 }, { extra: 1 },
        { api_formats: { chat_completions: 1, responses: false, messages: false } },
        { api_formats: { other: true } }, { api_formats: { responses: null } }, { api_formats: [] }, { api_formats: true }]) {
        assert.strictEqual(validBody(b), false, JSON.stringify(b));
    }
});
