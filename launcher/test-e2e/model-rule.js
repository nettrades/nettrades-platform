// =============================================================================
// FILE: launcher/test-e2e/model-rule.js
// PURPOSE:
//   "Which model answers?" (launcher/model-rule.js) in the real Launcher page,
//   under its Content Security Policy, with a stand-in for the Coordinator
//   (rules-stand-in.js). It checks that:
//     - Settings has the panel only when the Launcher administers a
//       Coordinator;
//     - it says which engines run, with which models, what each kind can do,
//       and what happens while one is away;
//     - filling something in changes nothing, and says what it would mean;
//       Save sends the rule, once, with the version it was decided on;
//     - a model that doesn't run is asked about before it is saved;
//     - when somebody else changed a rule in the meantime, both choices are
//       there, and nothing is overwritten unseen;
//     - the AI Router's list, a workspace with its own rule, the preview and
//       the earlier rules work;
//     - it can be used with the keyboard, and names are shown as text.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:model-rule   (needs a display). test/screens.test.js
//   runs it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, open, finish } = require('./screen');
const { OPEN, RESEARCH } = require('./rules-stand-in');

app.whenReady().then(async () => {
    const { js, until, violations } = await open('model-rule-stub-preload.js');
    const checks = {};
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const panel = "document.querySelector('.tab-content.active .model-rule')";
    const find = (what) => `${panel}.querySelector(${JSON.stringify(what)})`;
    const text = (what) => `${find(what)}.textContent`;
    const button = (name) => `[...${panel}.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(name)})`;
    // As with the keyboard: the control has the focus when it is used.
    const press = (what) => js(`${what}.focus(); ${what}.click(); 0;`);
    const focusOn = (key) => js(`document.activeElement.dataset.key === ${JSON.stringify(key)}`);
    const card = (choice) => press(find(`[data-choice=${choice}] input`));
    const fill = (key, value, event = 'change') => js(`(() => { const e = ${find(`[data-key="${key}"]`)}; e.value = ${JSON.stringify(value)}; e.dispatchEvent(new Event('${event}')); })(); 0;`);
    const changesAsked = () => js('window.__rules.changesAsked()');
    const last = async () => (await js('window.__rules.asked()')).filter((a) => a.method === 'PUT').at(-1);
    const saved = `${text('.model-rule-status')}.startsWith('Saved.')`;
    const now = (words) => `${text('.model-rule-now')}.includes(${JSON.stringify(words)})`;
    const settings = async () => { await js("switchTab('chat'); switchTab('org-models'); 0;"); await until('the screen', "document.querySelector('.tab-content.active .organisation')?.textContent.length > 20"); };

    // Somebody at their own computer, then an administrator.
    await settings();
    await until('why there is nothing to set', "document.querySelector('.tab-content.active').textContent.includes('This Launcher looks after this computer only')");
    checks.onlyForAnAdministrator = await js(`!${panel}`);
    await js("window.__rules.administers(true); 0;");
    await settings();
    await until('the panel', `${panel} && ${find('.model-rule-cards')}`);
    checks.whatIsInForce = await js(`${now('Now: people choose freely.')} && ${find('[data-choice=any]')}.textContent.includes('✓ In force') && ${panel}.querySelectorAll('[data-choice] :checked').length === 1`);
    checks.nothingToSaveYet = await js(`${button('Save')}.disabled && !${find('.model-rule-unsaved')}`);

    // What there is to choose from.
    const engines = await js(`[...${panel}.querySelectorAll('.model-rule-engines > ul > li')].map((e) => [...e.children].map((c) => [...c.childNodes].map((n) => n.textContent).join(' | ')))`);
    checks.whatRunsHere = same(engines, [
        ['quick-model | on the NODEs', '✓ ready'],
        ['acme-assistant@v3 | on the RPC cluster office <i>1</i>: one model for everyone', 'Not now: it is loading the model'],
        ['big-model | on engine-b (vLLM)', '✓ ready'],
    ]);
    checks.whatEachEngineCanDo = await js(`(() => { const t = ${text('.model-rule-engines details')}; return t.includes('One model at a time.') && t.includes('Another model: Every computer loads its part.') && t.includes('It makes a larger model possible, not faster answers.') && !t.includes('Dynamo'); })()`);
    checks.whyTheUsualModel = await js(`${text('.model-rule-meaning')}.includes('When a request names no model, big-model answers: the installation is set up like this')`);

    // Always the same model.
    await card('fixed');
    checks.saysWhatIsMissing = await js(`${text('.model-rule-meaning')}.includes('Choose the model.') && ${button('Save')}.disabled`);
    checks.keyboardStaysOnTheCard = await focusOn('choice-fixed');
    await fill('model', 'acme-assistant@v3');
    await press(find('[data-key=others-use_default]'));
    await js(`${find('[data-key=temperature]')}.closest('details').open = true; 0;`);
    await fill('temperature', '0', 'input');
    checks.saysWhatHappensWhileItIsAway = await js(`${text('.model-rule-meaning')}.includes('Only the RPC cluster runs it.') && [...${find('[data-key=model]')}.options].some((o) => o.textContent === 'acme-assistant@v3 · RPC cluster')`);
    checks.saysWhatItMeans = await js(`(${text('.model-rule-meaning')}).includes('Every answer comes from acme-assistant@v3.') && (${text('.model-rule-meaning')}).includes('acme-assistant@v3 answers instead') && (${text('.model-rule-meaning')}).includes('written with temperature 0')`);
    checks.nothingChangesBeforeSave = (await changesAsked()).length === 0 && await js(`!!${find('.model-rule-unsaved')}`);
    await press(button('Save'));
    await until('that it was saved', saved);
    const FIXED = { ...OPEN, choice: 'fixed', models: ['acme-assistant@v3'], default_model: 'acme-assistant@v3', other_models: 'use_default', temperature: 0 };
    checks.savedOnce = same(await changesAsked(), ['PUT /model-rules/organisation?version=0']) && same((await last()).body, FIXED);
    checks.whoDecidedIt = await js(`${now('Now: always acme-assistant@v3. Set by Ada <b>L.</b> on ')}`);
    checks.foldedPartsStayOpen = await js(`${find('[data-key=temperature]')}.closest('details').open`);

    // The next version, before it runs.
    await js(`${find('[data-key=by-name]')}.closest('details').open = true; ${find('[data-key=by-name]')}.value = ' acme-assistant@v4 '; 0;`);
    await press(button('Add'));
    checks.aNewNameIsChosen = await js(`${find('[data-key=model]')}.value === 'acme-assistant@v4'`);
    await press(button('Save'));
    await until('the question', `${find('.model-rule-question strong')}`);
    checks.asksFirst = await js(`${text('.model-rule-question')}.startsWith("acme-assistant@v4 doesn't run now") && document.activeElement.textContent === 'Go back'`);
    await press(button('Go back'));
    checks.noKeepsTheRule = await js(`!${find('.model-rule-question strong')} && ${now('always acme-assistant@v3')} && ${find('[data-key=model]')}.value === 'acme-assistant@v4' && !${button('Save')}.disabled`);
    await press(button('Save'));
    await until('the question again', `${find('.model-rule-question strong')}`);
    await press(button('Save anyway'));
    await until('the rule for the next version', `${saved} && ${now("acme-assistant@v4 doesn't run now.")}`);
    checks.savedAnyway = (await changesAsked()).at(-1) === 'PUT /model-rules/organisation?version=1&even_if_not_served=true';

    // Two administrators at the same time: a list, and the AI Router.
    await card('listed');
    checks.oldMessagesGo = await js(`${text('.model-rule-status')} === ''`);
    await press(find('[data-key="tick-big-model"]'));
    await press(find('[data-key="tick-quick-model"]'));
    await fill('first', 'auto');
    await fill('add', 'quick-model');
    await fill('add', 'big-model');
    await press(find('[data-key="up-big-model"]'));
    await press(find('[data-key="images-big-model"]'));
    checks.theRoutersOrder = same(await js(`[...${panel}.querySelectorAll('.model-rule-model')].map((e) => e.textContent)`), ['big-model · engine-b', 'quick-model · NODEs']);
    checks.keyboardStaysOnTheTick = await focusOn('images-big-model');
    await js(`window.__rules.elsewhere('organisation', { choice: 'auto', default_model: 'auto' }, 'Grace'); 0;`);
    await press(button('Save'));
    await until('that somebody else was quicker', `${text('.model-rule-status')}.startsWith("The AI Router's list is saved, but not the rule: somebody else changed a rule in the meantime.")`);
    checks.bothChoicesAreThere = await js(`${now('Now: the AI Router chooses. Set by Grace')} && ${find('[data-choice=listed] input')}.checked && ${find('[data-key="tick-big-model"]')}.checked`);
    await press(button('Save'));
    await until('the list', `${saved} && ${now('Now: people choose from big-model and quick-model.')}`);
    const router = (await js('window.__rules.asked()')).filter((a) => a.method === 'PUT' && a.path === '/router-policy');
    checks.theRoutersListIsSaved = router.length === 1 && same(router[0].body, {
        failover: true, max_attempts: 3, wait_target_ms: 3000, first_token_limit_seconds: 120,
        auto_models: [{ model: 'big-model', images: true, tools: true, context_tokens: null }, { model: 'quick-model', images: false, tools: true, context_tokens: null }],
    });
    checks.theList = same((await last()).body, { ...OPEN, choice: 'listed', models: ['big-model', 'quick-model'], default_model: 'auto', other_models: 'use_default', temperature: 0 });

    // One workspace with its own rule, and back.
    await fill('scope', RESEARCH);
    checks.aWorkspaceFollowsEveryone = await js(`${now("Research <i>x</i> follows everyone's rule: people choose from big-model and quick-model.")} && !${button("Follow everyone's rule again")}`);
    await card('fixed');
    await fill('model', 'big-model');
    await press(button('Save for Research <i>x</i>'));
    await until('its own rule', `${saved} && ${now('Now: always big-model.')}`);
    checks.onlyThatWorkspace = (await last()).path === `/model-rules/${RESEARCH}?version=4`;
    await press(button("Follow everyone's rule again"));
    await until("everyone's rule there", `${text('.model-rule-status')} === "Research <i>x</i> follows everyone's rule again."`);
    checks.takenAway = (await changesAsked()).at(-1) === `DELETE /model-rules/${RESEARCH}?version=5`;
    await fill('scope', 'organisation');

    // Try it, and the earlier rules.
    await card('fixed');
    await fill('model', 'big-model');
    await js(`(() => { const d = [...${panel}.querySelectorAll('details')].find((e) => e.textContent.startsWith('Try it')); d.open = true; d.querySelector('input[type=text]').value = 'gpt-4o'; })(); 0;`);
    const before = (await changesAsked()).length;
    await press(button('Show'));
    await until('what would happen', `${panel}.textContent.includes("gpt-4o doesn't: the organisation uses only big-model.")`);
    checks.tryingChangesNothing = (await changesAsked()).length === before && await js(`${panel}.textContent.includes('big-model answers, on the NODEs, probably after 0.4 seconds.') && ${panel}.textContent.includes('Not asked: engine-b (it is resting).')`);
    await press(button('Go back to the rule in force'));
    checks.goesBack = await js(`${find('[data-choice=listed] input')}.checked && ${button('Save')}.disabled`);
    await js(`[...${panel}.querySelectorAll('details')].find((e) => e.textContent.startsWith('Earlier rules')).open = true; 0;`);
    await until('the earlier rules', `${panel}.querySelectorAll('.model-rule-changes li').length === 6`);
    checks.theLastFirst = await js(`${text('.model-rule-changes li')}.startsWith("Research <i>x</i>: follows everyone's rule") && !${find('.model-rule-changes li:first-child button')}`);
    await press(`${panel}.querySelectorAll('.model-rule-changes li')[5].querySelector('button')`);
    checks.anEarlierRuleIsFilledIn = await js(`${find('[data-choice=fixed] input')}.checked && ${find('[data-key=model]')}.value === 'acme-assistant@v3' && !${button('Save')}.disabled`) && (await changesAsked()).length === before;

    checks.everyFieldHasAName = await js(`[...${panel}.querySelectorAll('input, select')].every((e) => e.closest('label') || e.getAttribute('aria-label'))`);

    // A Coordinator that doesn't answer.
    await js("window.__rules.down(\"The Coordinator can't be reached (ECONNREFUSED).\"); 0;");
    await settings();
    await until('that it can not be reached', `${panel} && ${panel}.textContent.includes('ECONNREFUSED')`);
    checks.noRuleWithoutAnAnswer = await js(`!${find('.model-rule-cards')}`);
    await js("window.__rules.down(''); 0;");
    await press(button('Try again'));
    await until('the panel again', `${find('.model-rule-cards')}`);

    checks.nothingBecameHtml = await js(`!${panel}.querySelector('b, i, img')`);
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
