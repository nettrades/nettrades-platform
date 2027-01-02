// =============================================================================
// FILE: launcher/test-e2e/models.js
// PURPOSE:
//   Getting a model and using it, in the real Launcher page under its Content
//   Security Policy, with a stand-in for the NODE (models-stub-preload.js):
//     - the first model: the one that suits this computer comes first, one
//       click downloads it, and Downloads and the menu show it on every
//       screen; what a person opened or has the focus on stays;
//     - pause, continue, cancel (which asks first), and a failure that can go
//       on from the other site;
//     - when it is here: its settings, chat, stop, and delete (which asks first);
//     - typing filters our own list and sends nothing; the search on Hugging
//       Face shows the version for this computer first;
//     - a small computer: what is too large for it is folded away;
//     - an organisation's rule: what may not run is not offered, and says so;
//     - a full drive: the buttons say so before anybody waits for a download;
//     - the welcome: it can be hidden while the download goes on, and the
//       chat starts when the model is here;
//     - a pause, for an hour, and its end (#173);
//     - "Connect apps": the address, a key and the model's name.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:models   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { clipboard } = require('electron');
const { app, open, finish, wait } = require('./screen');

const GiB = 1024 ** 3;
const GEMMA = 'gemma-4-26B_q4_0-it.gguf'; // what a 16 GB graphics card gets
const GEMMA_ID = 'gemma-4-26b-a4b-it-qat-q4_0';
const SMALL = 'bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517'; // Qwen3.5 0.8B of our catalogue
const checks = {};
const violations = [];
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** The page with a stand-in NODE, and short ways to look at it and to press its buttons. */
async function start(env = {}) {
    for (const name of ['NT_TEST_FILES', 'NT_TEST_COMPUTER', 'NT_TEST_FIRST', 'NT_TEST_RULE', 'NT_TEST_OWN', 'NT_TEST_FREE_GB']) delete process.env[name];
    Object.assign(process.env, env);
    const page = await open('models-stub-preload.js');
    violations.push(page.violations);
    await page.js(`
        window.textOf = (sel) => { const e = document.querySelector(sel); return e && e.checkVisibility() ? e.textContent.trim() : ''; };
        window.namesIn = (sel) => [...document.querySelectorAll(sel + ' > li > .model-top .model-name')].filter((e) => e.checkVisibility()).map((e) => e.textContent);
        window.buttonIn = (sel, text) => [...document.querySelectorAll(sel + ' button')].find((b) => b.checkVisibility() && b.textContent === text);
        0;`);
    const { js, until } = page;
    return {
        ...page,
        press: async (sel, text) => {
            await until(`the button "${text}" in ${sel}`, `buttonIn(${JSON.stringify(sel)}, ${JSON.stringify(text)})`);
            await js(`buttonIn(${JSON.stringify(sel)}, ${JSON.stringify(text)}).click(); 0;`);
        },
        shows: (sel, text) => until(`"${text}" in ${sel}`, `textOf(${JSON.stringify(sel)}).includes(${JSON.stringify(text)})`),
        calls: (name) => js(`window.__node.calls(${JSON.stringify(name)})`),
        node: (what) => js(`window.__node.${what}; 0;`),
        show: (tab) => js(`switchTab('${tab}'); 0;`),
    };
}

async function aFullDrive() {
    const { until, js, show } = await start({ NT_TEST_FREE_GB: '9.4' });
    await show('models');
    await until('our models', `namesIn('#node-catalog-body').length > 3`);
    const buttons = `Object.fromEntries([...document.querySelectorAll('#node-catalog-body > li')].map((li) => [li.dataset.id,
        [li.querySelector('.model-off')?.textContent || '', li.querySelector('.catalog-download').classList.contains('btn-primary')]]))`;
    const seen = await js(buttons);
    checks.aFullDriveIsSaidBefore = same(seen[GEMMA_ID], ['Too little room on the drive', false])
        && same(seen['gemma-4-12b-it-qat-q4_0'], ['', true]);
}

async function aModel() {
    const { js, until, press, shows, calls, node, show, win } = await start();
    const best = '#node-catalog-body .model-best';
    const track = `${best} .track`;
    const bar = '.downloads-bar .bar-item';
    const count = '.nav-item[data-tab=downloads] .nav-count';
    await show('models');
    await until('our models', `namesIn('#node-catalog-body').length > 3`);
    checks.noModelYet = await js(`textOf('.models').includes('No model yet.') && namesIn('#node-models-body').length === 0 `);
    checks.theBestOneIsFirst = await js(`namesIn('#node-catalog-body')[0] === 'Gemma 4 26B A4B' && textOf('${best} .model-tag') === 'Recommended for this computer'
        && textOf('${best} .model-facts') === 'Runs well on this computer · Google (United States)' && !!buttonIn('${best}', 'Download 13.4 GB')`);
    checks.nothingIsOnItsWay = await js(`textOf('${count}') === ''`);

    // Download it, look at its details, and see it from another screen.
    await press(best, 'Download 13.4 GB');
    await shows(`${track} .track-text`, 'Connecting to Hugging Face (United States)…');
    checks.askedOnceFromThePreferredSite = same(await calls('nodeCatalogDownload'), [[GEMMA_ID, 'huggingface']]);
    await press(best, 'Details');
    await shows(`${best} .model-details`, 'SHA-256 3eca3b8f');
    await js(`buttonIn('${track}', 'Pause').focus(); window.__pause = document.activeElement; 0;`);
    await node(`move('${GEMMA}', ${5.8 * GiB}, ${85 * 1024 * 1024})`);
    await shows(`${track} .track-text`, '5.8 GB of 13.4 GB · 85 MB/s · about 2 minutes left');
    checks.focusAndDetailsStay = await js(`document.activeElement === window.__pause && window.__pause.textContent === 'Pause' && document.querySelector('${best} .model-details').checkVisibility()`);
    checks.itSaysHowFarItIs = await js(`document.querySelector('${track} [role="progressbar"]').getAttribute('aria-valuenow') === '43'`);
    await show('settings');
    await shows(count, '43%'); // whichever screen is open
    await show('downloads');
    await shows(bar, '5.8 GB of 13.4 GB');
    checks.shownOnEveryScreen = await js(`textOf('${bar} .bar-name') === 'Gemma 4 26B A4B' && textOf('${count}') === '43%'`);
    await show('chat');
    await shows('#tab-chat .welcome-message', 'Gemma 4 26B A4B is on its way');

    // Pause and continue, from Downloads; cancel asks first.
    await show('downloads');
    await press(bar, 'Pause');
    await shows(bar, 'Paused · 5.8 GB of 13.4 GB');
    await show('models');
    await press(best, 'Cancel');
    await shows(track, 'Delete the 5.8 GB that have arrived?');
    await press(best, 'Keep');
    await shows(track, 'Paused');
    checks.cancelAsksFirst = same(await calls('nodeDownloadRemove'), []);
    await press(best, 'Continue');
    await until('Pause again', `buttonIn('${best}', 'Pause')`);

    // It fails: why, and the other site, which goes on with the same file.
    await node(`end('${GEMMA}', 'the site answered 503 <img src=x>')`);
    await shows(track, 'The download stopped: The site answered 503 <img src=x>. 5.8 GB of 13.4 GB are here and stay.');
    checks.theReasonIsText = await js("!document.querySelector('.models img, .downloads-bar img')");
    await press(best, 'Try ModelScope (China)');
    await shows(track, 'Connecting to ModelScope (China)…');
    checks.theOtherSite = same((await calls('nodeCatalogDownload')).at(-1), [GEMMA_ID, 'modelscope']);

    // It is here. Downloads offers the chat, and the chat starts it.
    await node(`end('${GEMMA}')`);
    await until('the model on this computer', "namesIn('#node-models-body')[0] === 'Gemma 4 26B A4B'");
    checks.notOfferedAgain = await js("!namesIn('#node-catalog-body').includes('Gemma 4 26B A4B')");
    await show('downloads');
    await shows(bar, '✓ On this computer');
    checks.theLineIsGone = await js(`!document.querySelector('${bar} .track').checkVisibility()`);
    await press(bar, 'Chat');
    await until('the chat with it', "document.querySelector('#tab-chat.active #chat-input') && state.selectedModel === 'node:" + GEMMA + "'");
    await until('that it was started', "window.__node.calls('nodeLoadModel').length === 1");
    checks.chatStartsIt = same(await calls('nodeLoadModel'), [[GEMMA]]);
    await show('downloads');
    checks.nothingIsLeftToSay = await js("!document.querySelector('.downloads-bar').checkVisibility() && document.querySelector('#downloads-page').textContent.includes('Nothing is on its way')");

    // Its settings: everything is automatic until a person chooses.
    const row = '#node-models-body .model-here';
    const form = `${row} .model-settings`;
    await show('models');
    await shows(`${row} .model-tag`, 'Running');
    await press(row, 'Details');
    await press(row, 'Settings');
    await until('the settings', `buttonIn('${form}', 'Save')`);
    const lists = `[...document.querySelectorAll('${form} select')]`;
    checks.settingsStartAutomatic = await js(`${lists}.length === 3 && ${lists}.every((s) => s.value === '' && s.selectedOptions[0].textContent.startsWith('Automatic')) && document.activeElement === ${lists}[0]`);
    checks.everyListHasItsName = await js(`${lists}.map((s) => s.labels[0].textContent).join() === 'Context length,Graphics card,Temperature'`);
    await js(`{ const [length, , warmth] = ${lists}; length.value = '8192'; warmth.value = '0'; } 0;`);
    if (process.env.SHOTS) { win.showInactive(); await js(`document.querySelector('${form}').scrollIntoView({ block: 'center' }); 0;`); await wait(500); require('node:fs').writeFileSync(`${process.env.SHOTS}/model-settings.png`, (await win.webContents.capturePage()).toPNG()); }
    await press(form, 'Save');
    await shows(form, 'Saved. The model starts again with this at the next question.');
    checks.settingsSaved = same(await calls('nodeModelSettingsSave'), [[GEMMA, { context_length: 8192, graphics_card: '', temperature: 0 }]]);
    await node("set({ settingsError: 'the disk is full <img src=x>' })");
    await press(form, 'Save');
    await shows(form, 'Not saved: the disk is full <img src=x>');
    await press(form, 'Close');
    await press(row, 'Settings');
    await shows(form, "The settings can't be read: the disk is full <img src=x>");
    checks.aSettingsReasonIsText = await js("!document.querySelector('.models img')");
    await node("set({ settingsError: '' })");
    await press(form, 'Close');
    await press(row, 'Settings');
    await until('the settings again', `buttonIn('${form}', 'Save')`);
    checks.settingsAreKept = await js(`${lists}.map((s) => s.value).join() === '8192,,0'`);
    await press(form, 'Close');
    checks.settingsClose = await js(`!document.querySelector('${form}').checkVisibility() && document.activeElement.textContent === 'Details'`);
    await press(row, 'Details'); // closes them

    // Stop it, and delete it.
    await press(row, 'Stop');
    await until('that it was stopped', `window.__node.calls('nodeUnloadModel').length === 1 && !buttonIn('${row}', 'Stop')`);
    await press(row, 'Details');
    await press(row, 'Delete from this computer');
    await shows(`${row} .model-question`, 'Delete Gemma 4 26B A4B? 13.4 GB become free');
    checks.deleteAsksFirst = await js("document.activeElement.textContent === 'Keep'") && same(await calls('nodeModelDelete'), []);
    await press(`${row} .model-question`, 'Delete');
    await until('an empty list', "textOf('.models').includes('No model yet.')");
    checks.deleted = same(await calls('nodeModelDelete'), [[GEMMA]]);
    await until('it can be downloaded again', `buttonIn('${best}', 'Download 13.4 GB')`);
    win.destroy();
}

async function aSearch() {
    const { js, until, press, shows, calls, show, win } = await start();
    const type = (words) => js(`{ const i = document.getElementById('model-search'); i.value = ${JSON.stringify(words)}; i.dispatchEvent(new Event('input', { bubbles: true })); } 0;`);
    const send = () => js("document.querySelector('.models-search').requestSubmit(); 0;");
    await show('models');
    await until('our models', "namesIn('#node-catalog-body').length > 3");
    await type('code');
    await until('only what matches', "namesIn('#node-catalog-body').join() === 'Muse Glimmer 1.5 30B'");
    checks.typingSendsNothing = same(await calls('hfSearch'), []);
    checks.itSaysWhereTheWordsGo = await js("textOf('.models').includes('Press Enter to search Hugging Face (United States) too. Only the words you type are sent there.')");
    await send();
    await shows('#model-search-results', 'Qwen3-Coder-30B-A3B-Instruct');
    checks.searchedOnce = same(await calls('hfSearch'), [['code']]);
    checks.aLicenceThatIsMissing = await js("textOf('#model-search-results').includes('licence not stated: check before use')");
    await press('.model-found', 'Show versions');
    await shows('.model-versions', 'Best for this computer');
    checks.theVersionForThisComputerFirst = await js(`namesIn('.model-found .model-versions > ul').join() === 'Q8_0' && textOf('.model-versions summary') === 'Other versions (3)'`);
    await press('.model-versions', 'Download 30.3 GB');
    await until('the download', "window.__node.calls('hfDownload').length === 1");
    checks.theVersionThatWasChosen = same(await calls('hfDownload'), [['unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF', 'Qwen3-Coder-30B-A3B-Instruct-Q8_0.gguf', 'huggingface']]);
    await type('');
    await until('our models again', "namesIn('#node-catalog-body').length > 3 && !document.getElementById('model-search-results').checkVisibility()");
    win.destroy();
}

async function aSmallComputer() {
    const { js, until, press, shows, calls, node, show, win } = await start({ NT_TEST_COMPUTER: 'small', NT_TEST_FIRST: '1' });
    const file = 'Qwen3.5-4B-Q4_K_M.gguf';
    const card = '.dialog.welcome';
    await shows(card, 'Graphics card: none found, so models run on the processor');
    checks.theWelcomeSuggestsASmallOne = await js(`textOf('${card} .welcome-model') === 'Qwen3.5 4B, 2.6 GB to download'`);
    await press(card, 'Download and start');
    await node(`move('${file}', ${1.3 * GiB}, ${20 * 1024 * 1024})`);
    await shows(card, '1.3 GB of 2.6 GB');
    await press(card, 'Hide');
    await show('downloads');
    await shows('.downloads-bar', '1.3 GB of 2.6 GB');
    checks.hidingKeepsTheDownload = await js("!document.querySelector('.dialog.welcome')") && same(await calls('nodeDownloadRemove'), []) && same(await calls('nodeDownloadPause'), []);

    await show('models');
    await until('our models', "namesIn('#node-catalog-body').length > 2");
    checks.tooLargeIsFolded = await js(`textOf('.model-others summary') === '6 models are too large for this computer' && !namesIn('#node-catalog-body').includes('Gemma 4 26B A4B')`);
    await js("document.querySelector('.model-others summary').click(); 0;");
    await until('the large ones', "namesIn('.model-others > ul').includes('Gemma 4 26B A4B')");
    checks.andSaysSo = await js("[...document.querySelectorAll('.model-others .model-fit')].every((e) => e.textContent === 'Too large for this computer') && !document.querySelector('.model-others .btn-primary')");

    // The welcome again, and it stays open: the chat starts when the model is here.
    await js('showWelcome(); 0;');
    await shows(card, '1.3 GB of 2.6 GB');
    await node(`end('${file}')`);
    await until('the chat', `!document.querySelector('.dialog.welcome') && document.querySelector('#tab-chat.active') && state.selectedModel === 'node:${file}'`);
    await until('that it was started', "window.__node.calls('nodeLoadModel').length === 1");
    checks.theChatStartsByItself = same(await calls('nodeLoadModel'), [[file]]);
    win.destroy();
}

async function anOrganisationsRule() {
    const { js, until, show, win } = await start({ NT_TEST_FILES: JSON.stringify([GEMMA]), NT_TEST_OWN: JSON.stringify({ choice: 'listed', models: [{ name: 'The small one', sha256: SMALL }] }) });
    await show('models');
    await until('the rule', "textOf('.models').includes('Your organisation allows these models on this computer: The small one.')");
    checks.whatIsNotAllowedSaysSo = await js(`textOf('#node-models-body .model-tag') === 'Not allowed' && !buttonIn('#node-models-body', 'Chat') && !!buttonIn('#node-models-body', 'Details')`);
    checks.onlyWhatIsAllowedIsOffered = await js("[...document.querySelectorAll('#node-catalog-body .catalog-download')].map((b) => b.getAttribute('aria-label')).join()") === 'Download Qwen3.5 0.8B, 508 MB';
    if (process.env.SHOTS) { await wait(400); require('node:fs').writeFileSync(`${process.env.SHOTS}/models-rule.png`, (await win.webContents.capturePage()).toPNG()); }
    await show('chat');
    await until('the chat', "document.querySelector('#chat-model option')?.textContent === 'No model yet'");
    checks.theChatOffersNoRefusal = true;
    win.destroy();
}

async function aPause() {
    const { js, until, press, shows, calls, show, win } = await start({ NT_TEST_FILES: JSON.stringify([GEMMA]) });
    await show('home');
    await press('.tiles', 'Pause NETTRADES…');
    await until('the question', "document.activeElement.getAttribute('aria-label') === 'Pause NETTRADES'");
    const picture = async (name) => { if (process.env.SHOTS) { win.showInactive(); await wait(300); require('fs').writeFileSync(`${process.env.SHOTS}/${name}.png`, (await win.webContents.capturePage()).toPNG()); } };
    await picture('pause-ask');
    checks.nothingBeforeTheChoice = same(await calls('nodePolicySet'), []);
    await press('.dialog', 'For 1 hour');
    await shows('.hero h2', 'Paused until ');
    const [[{ paused_until: end }]] = await calls('nodePolicySet');
    checks.anHour = Math.abs(new Date(end) - Date.now() - 3600000) < 60000;
    checks.notTwice = await js("!buttonIn('.tiles', 'Pause NETTRADES…')");
    await picture('paused');
    await press('.hero', 'Continue now');
    await shows('.hero h2', 'Your AI is ready');
    checks.goesOn = same((await calls('nodePolicySet')).pop(), [{ paused_until: null }]);
    win.destroy();
}

async function otherPrograms() {
    const { js, until, press, shows, calls, show, click, win } = await start({ NT_TEST_FILES: JSON.stringify([GEMMA]) });
    await show('connect');
    await shows('#node-address-section', 'http://127.0.0.1:47800/v1');
    await shows('#node-names-section', GEMMA);
    checks.theModelByItsName = await js("textOf('#node-names-section .connect-what') === 'Gemma 4 26B A4B' && !buttonIn('#node-names-section', 'Get a model')");
    // Each can be copied. The window is hidden: tell the page that it has the
    // focus, as it has when a person clicks in it.
    win.webContents.debugger.attach();
    await win.webContents.debugger.sendCommand('Emulation.setFocusEmulationEnabled', { enabled: true });
    const copied = [];
    for (const sel of ['#node-address-section .connect-line:nth-of-type(1)', '#node-address-section .connect-line:nth-of-type(2)', '#node-names-section .connect-line']) {
        clipboard.clear();
        await click(`document.querySelector('${sel} button')`);
        for (let i = 0; i < 200 && !(await clipboard.readText()); i++) await wait(25);
        copied.push(await clipboard.readText());
    }
    checks.eachCanBeCopied = same(copied, ['http://127.0.0.1:47800/v1', 'http://127.0.0.1:47800', GEMMA]);
    await js("document.getElementById('node-key-name').value = 'Editor <b>1</b>'; 0;");
    await press('#node-keys-section', 'Create key');
    await shows('#node-keys-list', 'Editor <b>1</b>');
    checks.theKeyIsShownOnce = await js("document.querySelector('#node-key-shown code').textContent.startsWith('ntk_') && !document.querySelector('#node-keys-list b')");
    checks.askedForTheKey = same(await calls('nodeKeyCreate'), [[{ name: 'Editor <b>1</b>', scopes: ['inference', 'models:read'], expiresInDays: 90 }]]);
    await press('#node-key-shown', 'Done');
    await until('that it is gone', "!document.querySelector('#node-key-shown code')");
    checks.goneFromThePage = await js("!document.body.innerHTML.includes('ntk_')");
    await shows('#node-policy-section', 'OpenAI Chat Completions');
    win.destroy();
}

app.whenReady().then(async () => {
    await aModel();
    await aSearch();
    await aSmallComputer();
    await aFullDrive();
    await anOrganisationsRule();
    await aPause();
    await otherPrograms();
    checks.noCspViolation = violations.flat().length === 0;
    finish(checks, { violations: violations.flat() });
});
