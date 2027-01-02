// =============================================================================
// FILE: launcher/page/settings.js
// PURPOSE:
//   Settings. Everything takes effect at once and says so; there is no Save,
//   except for an address, which is checked first.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global askFirst, h, fill, state, views, head, action, chip, facts, setting, versionLabel, ask, reason, showToast, showWelcome, switchTab, setViewLevel, updateText, majorButtons, restartForUpdate, openDeployStep, forgetDownloadPrefs,
   ChatFiles, DownloadSites, ModeSwitch, PolicyView, SellingView */
/* exported operationalMode */

/** One of a few, as buttons beside each other: [value, words]. does(value) returns what went wrong, or nothing. */
function choice(name, options, value, does) {
    const box = h('div', { class: 'choice', role: 'radiogroup', 'aria-label': name }, options.map(([v, words]) => {
        const radio = h('input', { type: 'radio', name, value: v, change: async () => {
            const wrong = await does(v);
            if (wrong) { showToast(`Not saved: ${wrong}`, 'error', 9000); box.querySelector(`[value="${value}"]`).checked = true; } else value = v;
        } });
        radio.checked = v === value;
        return h('label', {}, radio, words);
    }));
    return box;
}

/** A switch. does(on) returns what went wrong, or nothing. */
function toggle(name, on, does, props = {}) {
    const box = h('input', { type: 'checkbox', class: 'switch', role: 'switch', 'aria-label': name, ...props, change: async () => {
        box.disabled = true;
        const wrong = await does(box.checked);
        box.disabled = false;
        if (wrong) { box.checked = !box.checked; showToast(`Not saved: ${wrong}`, 'error', 9000); }
    } });
    box.checked = on;
    return box;
}
const wrongOf = (r) => (r.success ? '' : reason(r));

/** A page of settings, whose lines come from what has to be asked first. */
const page = (title, about, lines) => function () {
    const box = h('div', { class: 'stack' }, h('p', { class: 'muted' }, 'Looking…'));
    const draw = async () => fill(box, ...(await lines(draw)).filter(Boolean));
    draw();
    return h('div', {}, head(title, about), box);
};
const rows = (...inside) => h('div', { class: 'rows' }, inside);

// ─── General ─────────────────────────────────────────────────────────────────

/** Languages to check, and the words that the person added. macOS has these in its own settings. */
function spellingLines(r, again) {
    if (!r.success) return [setting('Check spelling', `This can't be shown now: ${reason(r)}`)];
    if (r.bySystem) return [];
    if (!r.languages.length) return [setting('Check spelling', 'This copy of the Launcher came without dictionaries.')];
    const wanted = () => [...box.querySelectorAll('input')].filter((i) => i.checked).map((i) => i.value);
    const box = h('div', { class: 'choice', role: 'group', 'aria-label': 'Check spelling', id: 'spelling' }, r.languages.map(({ id, name, on }) => {
        const one = h('input', { type: 'checkbox', value: id, change: async () => {
            const wrong = wrongOf(await ask('spellingSet', wanted()));
            if (wrong) { one.checked = !one.checked; showToast(`Not saved: ${wrong}`, 'error', 9000); }
        } });
        one.checked = on;
        return h('label', {}, one, name);
    }));
    const forget = (word) => action(`${word} ×`, async () => {
        const wrong = wrongOf(await ask('spellingForget', word));
        if (wrong) showToast(`Not removed: ${wrong}`, 'error', 9000);
        await again();
    }, 'btn-plain', { 'aria-label': `Remove ${word} from your words` });
    return [setting('Check spelling', 'Wrong words in your chat are underlined; the right mouse button shows corrections. It happens on this computer. Choose the languages that you write in, or none.', box),
        r.words.length > 0 && setting('Your words', 'Words that you added, which count as correct.', h('div', { class: 'buttons', id: 'own-words' }, r.words.map(forget)))];
}

views.settings = page('General', 'How the Launcher looks and starts.', async (again) => {
    const [theme, node, spelling, signedIn] = await Promise.all([ask('themeGet'), ask('nodeStatus'), ask('spellingGet'), ask('signInState')]);
    state.node = node;
    return [rows(
        signedIn.success && signInRow(signedIn, again),
        setting('Colours', 'As on your computer, or always the same.', choice('Colours', [['system', 'As the computer'], ['light', 'Light'], ['dark', 'Dark']], theme.theme || 'system', async (v) => wrongOf(await ask('themeSet', v)))),
        setting('Screens', 'Simple: your chat and your models. All: also a Coordinator, its computers and your organisation. Nothing is turned off.',
            choice('Screens', [['simple', 'Simple'], ['advanced', 'All']], state.viewLevel, async (v) => { await setViewLevel(v); })),
        ...spellingLines(spelling, again),
        setting('Work while the Launcher is closed', node.service ? 'A small program in the background answers other programs, also after a restart of the computer.'
            : 'Your models answer other programs only while the Launcher is open. A small program in the background can do it always. Your computer asks for your password.',
        node.service ? chip('On', 'good') : action('Turn on', async () => {
            const r = await ask('nodeInstallService');
            showToast(r.success ? 'It answers now also while the Launcher is closed' : `Not turned on: ${reason(r)}`, r.success ? 'success' : 'error', 9000);
            await again();
        }, '', { id: 'install-service' })),
        setting('Welcome', 'Looks at this computer again and recommends a model.', action('Show the welcome', () => showWelcome())))];
});

/**
 * Signing in to the organisation (#377). The browser asks for the password;
 * until it comes back, the button cancels.
 */
function signInRow(s, again) {
    const { person } = s;
    if (person) {
        const roles = person.roles.filter((r) => r !== 'member');
        return setting('Your organisation', `You are signed in to ${s.organisation} as ${person.name}${roles.length ? ` (${roles.join(', ')})` : ''}.${s.remembered ? '' : ' This computer has no keychain, so you sign in again after each start of the Launcher.'}`,
            action('Sign out', async () => {
                const r = await ask('signOut');
                showToast(r.told ? 'You are signed out' : 'You are signed out here. The Coordinator could not be told, and forgets this sign-in within two weeks', r.told ? 'success' : 'warning', 9000);
                await again();
            }, '', { id: 'sign-out' }));
    }
    const address = h('input', { type: 'url', id: 'sign-in-address', 'aria-label': 'The web address of your organisation', placeholder: 'https://ai.example.org', value: s.address });
    const enter = async () => {
        const answer = ask('signInBegin', address.value.trim());
        fill(line, h('span', { class: 'muted' }, 'Sign in on the page that opened in your browser.'), action('Cancel', () => ask('signInCancel'), '', { id: 'sign-in-cancel' }));
        const r = await answer;
        if (r.success) showToast(`You are signed in as ${r.person.name}`, 'success');
        else if (!/cancelled/.test(r.error)) showToast(`Not signed in: ${reason(r)}`, 'error', 12000);
        await again();
    };
    const line = h('div', { class: 'buttons' }, address, action('Sign in', enter, 'btn-primary', { id: 'sign-in' }));
    return setting('Your organisation', s.ended ? `${s.ended[0].toUpperCase()}${s.ended.slice(1)}.` : 'Sign in with the address that you open in the browser. Without an organisation you don\'t need this.', line);
}

// ─── Updates ─────────────────────────────────────────────────────────────────

const hour = (h24) => `${String(h24).padStart(2, '0')}:00`;

views.updates = page('Updates', 'New versions come in the background. You are asked only before a new major version. Your chats, models and settings stay.', async (again) => {
    const [r, plan, coordinator] = await Promise.all([ask('updateStateGet'), ask('updatePlanGet'), ask('coordinatorUpdates')]);
    const update = r.success ? r : null;
    const words = updateText(update);
    const { restart = false, from = 2, to = 5 } = plan;
    const updateActions = [];
    if (update && update.next) updateActions.push(...majorButtons(update, again));
    if (update && update.downloaded) updateActions.push(action('Restart now', restartForUpdate, 'btn-primary', { id: 'restart-now' }));
    else if (update && update.enabled) updateActions.push(action('Look now', async () => { const c = await ask('checkForUpdate'); if (!c.success) showToast(reason(c), 'error', 9000); await again(); }, '', { id: 'check-now' }));
    const save = async (change) => wrongOf(await ask('updatePlanSet', { restart, from, to, ...change }).then((x) => { again(); return x; }));
    const time = (name, key, value) => h('select', { 'aria-label': name, change: async (e) => {
        const wrong = await save({ [key]: Number(e.target.value) });
        if (wrong) showToast(`Not saved: ${wrong}`, 'error');
    } }, Array.from({ length: 24 }, (_, n) => h('option', { value: String(n), ...(n === value && { selected: '' }) }, hour(n))));
    return [
        h('h3', {}, 'This Launcher, its engine and the NODE'),
        rows(
            setting(`NETTRADES ${versionLabel(update ? update.current : state.version)}`, [words.state, words.next, words.mode].filter(Boolean).join(' '),
                updateActions.length ? h('div', { class: 'buttons' }, updateActions) : ''),
            update && update.enabled && setting('Restart by itself at night', 'An update that is ready is installed then, and the Launcher opens again. It waits while the computer is used, or while an answer, a download or an installation is on its way.',
                toggle('Restart by itself at night', restart, (on) => save({ restart: on }), { id: 'night-restart' })),
            update && update.enabled && restart && setting('Between', 'The time of this computer.', h('div', { class: 'buttons' }, time('From', 'from', from), 'and', time('To', 'to', to)))),
        h('h3', {}, 'The Coordinator on this computer'),
        coordinator.success ? h('div', {}, h('pre', { id: 'coordinator-updates' }, coordinator.text), h('div', { class: 'buttons section' },
            action('Update now', () => openDeployStep({ action: 'update' })),
            action('Choose when, and approve a new major version', () => switchTab('org-updates'), 'btn-plain')))
            : h('p', { class: 'muted' }, reason(coordinator)),
        h('p', { class: 'muted' }, 'On a computer that joined a Coordinator, its administrators decide whether updates come by themselves, and how soon.'),
    ];
});

// ─── Models ──────────────────────────────────────────────────────────────────

views['model-settings'] = page('Models', 'Where models come from, which may start, and what the computer does while they work.', async () => {
    const [sites, search, size, policy, node] = await Promise.all([ask('downloadSitesGet'), ask('hfSearchSettingsGet'), ask('nodeAdmissionSettingsGet'), ask('nodePolicyGet'), ask('nodeStatus')]);
    let prefs = DownloadSites.normalisePrefs(sites.success ? sites : null);
    const save = async (change) => {
        const r = await ask('downloadSitesSet', { ...prefs, ...change });
        if (r.success) { prefs = DownloadSites.normalisePrefs(r); forgetDownloadPrefs(); }
        return wrongOf(r);
    };
    return [rows(
        setting('Download from', 'Every model is checked to be the same file, whichever site it comes from. A site sees the internet address of this computer and what it downloads.',
            choice('Download from', ['huggingface', 'modelscope'].map((id) => [id, DownloadSites.siteLabel(id)]), prefs.preferred, (v) => save({ preferred: v }))),
        setting('Try the other site when a download fails', 'When this is off, you are asked first.', toggle('Try the other site when a download fails', prefs.autoFallback, (on) => save({ autoFallback: on }), { id: 'download-fallback' })),
        setting('Search Hugging Face', 'When you search for a model, the words that you type are sent there. When this is off, nothing is sent; our own list still works.',
            toggle('Search Hugging Face', search.enabled !== false, async (on) => wrongOf(await ask('hfSearchSettingsSet', on)), { id: 'model-search-setting' })),
        setting('Start models that may be too large', 'A model that needs more than the free memory can make the computer very slow, or stop.',
            toggle('Start models that may be too large', !!size.allowOversizedModels, async (on) => wrongOf(await ask('nodeAdmissionSettingsSet', { allowOversizedModels: on })), { id: 'oversized-models' })),
        unloadLine(policy), heatLine(policy), awakeLine(policy), othersLine(policy, node), awayLine(policy, node))];
});

/** How long a model stays loaded without a question (#173). */
function unloadLine(r) {
    const v = PolicyView.unloadView(r);
    const name = 'Stop a model that nobody uses';
    if (!v.ok) return setting(name, `This can't be shown now: ${r.success ? 'the NODE doesn\'t say' : reason(r)}`);
    return setting(name, 'So long after the last question. The computer has its memory back then, and your next question starts the model again. When a game or another program needs the memory of the graphics card, the model stops within about ten seconds.',
        choice(name, v.times, v.minutes, async (minutes) => wrongOf(await ask('nodePolicySet', { unload_after_minutes: minutes }))));
}

/** How hot the graphics card may get (#173). */
function heatLine(r) {
    const v = PolicyView.heatView(r);
    const name = 'Highest temperature of the graphics card';
    if (!v.ok) return setting(name, `This can't be shown now: ${r.success ? 'the NODE doesn\'t say' : reason(r)}`);
    return setting(name, 'When the card is hotter, new questions wait until it is 10 °C cooler. An answer that is being written has about two minutes to end. A lower limit makes the computer quieter and cooler, and answers pause more often.',
        choice(name, v.limits, v.limit, async (degrees) => wrongOf(await ask('nodePolicySet', { temperature_limit: degrees }))));
}

/** Whether the computer stays awake while the NODE works (#173). */
function awakeLine(r) {
    const v = PolicyView.awakeView(r);
    const name = 'Stay awake while it works';
    if (!v.ok) return setting(name, `This can't be shown now: ${r.success ? 'the NODE doesn\'t say' : reason(r)}`);
    return setting(name, 'The computer doesn\'t go to sleep by itself while an answer is written or a model is downloaded. The screen may still turn off. After that, and always on battery, it sleeps as you set it.',
        toggle(name, v.on, async (on) => wrongOf(await ask('nodePolicySet', { stay_awake: on })), { id: 'stay-awake' }));
}

/** Whether this computer answers questions of others in the organisation (#611). Nothing on a computer that belongs to none. */
function othersLine(r, node) {
    const v = PolicyView.othersView(r, node && node.data);
    if (!v) return null;
    const name = 'Answer questions of my organisation';
    return setting(name, `When you don't use the model, this computer can answer for other people: one question at a time, and up to four when nobody is at the computer. You always come first. ${v.says}`,
        toggle(name, v.on, async (on) => wrongOf(await ask('nodePolicySet', { answer_others: on })), { id: 'answer-others' }));
}

/** After how long nobody is at the computer (#173). Only where it answers for others. */
function awayLine(r, node) {
    const others = PolicyView.othersView(r, node && node.data);
    const v = PolicyView.awayView(r);
    if (!others || !others.allowed || !others.on || !v.ok) return null;
    const name = 'Nobody is here after';
    return setting(name, 'So long without keyboard or mouse. Then this computer can answer up to four people at the same time. It is so at once when you lock the screen, and never while a film or a video call keeps the screen on. NETTRADES writes down nowhere when you are here, and tells nobody.',
        choice(name, v.times, v.minutes, async (minutes) => wrongOf(await ask('nodePolicySet', { away_after_minutes: minutes }))));
}

// ─── Privacy ─────────────────────────────────────────────────────────────────

/** The three modes as buttons. where: 'computer' is this computer; else the organisation's, when this Launcher looks after one. */
function operationalMode(where) {
    const read = async () => {
        const r = where === 'computer' ? { scope: 'computer' } : await window.api.operationalModeGet();
        return r.scope === 'organisation' ? ModeSwitch.fromCoordinator(r) : ModeSwitch.fromNode(PolicyView.policyView(await window.api.nodePolicyGet()));
    };
    const panel = ModeSwitch.panel({ read, change: (_send, view, mode) => window.api.operationalModeSet({ scope: view.scope, mode }), asks: true });
    panel.refresh();
    return panel;
}

/** How long the chats on this computer are kept (#644). Greyed out where the organisation decides. */
function chatTime(r, again) {
    const v = PolicyView.chatsView(r);
    if (!v.ok) return setting('Delete chats automatically', `This can't be shown now: ${r.success ? 'the NODE doesn\'t say' : reason(r)}`);
    const times = v.locked || PolicyView.CHAT_TIMES.some(([n]) => n === v.days) ? PolicyView.CHAT_TIMES : [...PolicyView.CHAT_TIMES, [v.days, PolicyView.chatTime(v.days)]];
    const select = h('select', { id: 'chat-delete-days', 'aria-label': 'Delete chats automatically', change: async () => {
        const days = Number(select.value);
        const sooner = days && (!v.days || days < v.days);
        if (sooner && !await askFirst('Delete old chats?', `Chats whose last message is older than ${PolicyView.chatTime(days)} are deleted from this computer now, for good. Later ones follow when their time has come.`, 'Delete them', 'btn-danger')) { select.value = String(v.days); return; }
        const r2 = await ask('nodePolicySet', { chat_delete_days: days });
        showToast(r2.success ? 'Saved' : `Not saved: ${reason(r2)}`, r2.success ? 'success' : 'error', r2.success ? 3000 : 9000);
        await again();
    } }, times.map(([n, words]) => h('option', { value: String(n) }, words)));
    select.value = String(v.days);
    select.disabled = v.locked;
    if (v.locked) fill(select, h('option', {}, 'Set by your organisation'));
    return setting('Delete chats automatically', v.locked ? `${v.rule} This counts for chats that began after this computer joined it. Older ones are yours, and you can delete them.`
        : 'So long after the last message. Your chats are saved on this computer only, encrypted.', select);
}

views.privacy = page('Privacy', 'Where your questions and files may go. Nothing leaves this computer unless you choose it here.', async (again) => {
    const v = SellingView.viewOf(await ask('nodeSellingEligibility'));
    return [operationalMode('computer'), h('h3', {}, 'Your chats'), rows(chatTime(await ask('nodePolicyGet'), again)),
        h('h3', {}, 'Folders that a model may look into'), await folderRows(again),
        h('section', { class: 'card', id: 'node-selling-section' }, h('div', { class: 'card-head' }, h('h3', {}, 'Selling spare computing'), chip(v.title, v.state === 'yes' ? 'good' : '')),
            h('p', { class: 'muted' }, v.detail), v.reasons.length > 0 && h('ul', { class: 'plain' }, v.reasons.map((text) => h('li', {}, text))),
            h('p', { class: 'muted' }, 'Selling is off, and nobody can turn it on yet. It comes with the marketplace.'))];
});

/** Whether files in a folder may be changed, after asking each time. */
function mayChange(f, changed) {
    const box = h('input', { type: 'checkbox', 'aria-label': `Ask me about changes in ${f.path}`, change: async () => changed(await ask('nodeAgentChanges', f.path, box.checked)) });
    box.checked = f.changes;
    return h('label', { class: 'may-change', title: 'The model may then propose to make or change text files here. You see each change, and it is made only when you allow it.' }, box, 'May change files, asks first');
}

/** The folders of the assistant (#645), and what it did there. */
async function folderRows(again) {
    const r = await ask('nodeAgentGet');
    if (!r.success) return h('p', { class: 'bad-text' }, `They can't be shown now: ${reason(r)}`);
    const { available, why, folders, changes = {} } = r.data;
    const changed = async (a) => {
        if (!a.success) showToast(`Not changed: ${reason(a)}`, 'error', 9000);
        await again();
    };
    return rows(
        setting('In the chat', available ? 'Turn on “Look in my files” above a chat. The model can then list, read and search the text files in these folders. It changes nothing, unless you allow that for a folder below; then it shows you each change first and asks. Nothing leaves this computer. Files whose name begins with a dot, and links, are left out.' : `Not possible now: ${why}.`,
            available && action('Add a folder…', async () => changed(await ask('nodeAgentAdd')), '', { id: 'agent-add' })),
        folders.length > 0 && available && !changes.available && setting('Changing files', `Not possible now: ${changes.why || 'this NODE is too old for it'}.`),
        folders.map((f) => setting(f.name, f.path, changes.available && mayChange(f, changed), action('Remove', async () => changed(await ask('nodeAgentRemove', f.path)), '', { 'aria-label': `Remove ${f.path}` }))),
        h('div', { class: 'row' }, ChatFiles.record()));
}

// ─── The Coordinator's address ───────────────────────────────────────────────

views.connection = page('Coordinator address', 'Where this Launcher finds the Coordinator that it looks after. For your own computer, leave it as it is.', async () => {
    const [url, hub] = await Promise.all([window.api.getServerUrl(), window.api.getHubConfig()]);
    const line = (name, about, value, save) => {
        const field = h('input', { type: 'text', spellcheck: 'false', 'aria-label': name, class: 'address' });
        field.value = value || '';
        return setting(name, about, field, action('Save', async () => {
            const r = await save(field.value.trim());
            showToast(r.success ? 'Saved' : `Not saved: ${reason(r)}`, r.success ? 'success' : 'error', 9000);
        }));
    };
    return [rows(
        line('Web address', 'The address that people open in a browser.', url, (v) => ask('saveServerUrl', v)),
        line('AI Router', 'For the state of the computers and where answers come from.', hub.langgraph_url, (v) => ask('saveHubConfig', { langgraph_url: v })),
        line('Data centre engine', 'Dynamo or vLLM, where there is one.', hub.dynamo_url, (v) => ask('saveHubConfig', { dynamo_url: v }))),
    h('p', { class: 'muted' }, 'You are asked before the Launcher uses an address outside this computer: it sends its key there.')];
});

// ─── About ───────────────────────────────────────────────────────────────────

const SITE = 'https://github.com/nettrades/nettrades-platform';

views.about = () => h('div', { class: 'stack' }, head('About', 'NETTRADES, your own AI.'),
    h('div', { class: 'card' }, facts([['Version', versionLabel(state.version)], ['System', { win32: 'Windows', darwin: 'macOS', linux: 'Linux' }[state.platform] || state.platform], ['Licence', 'NETTRADES Source-Available 1.0, or a commercial licence'], ['Copyright', '© 2026 NETTRADES LIMITED']])),
    h('div', { class: 'buttons' }, action('Source code', () => window.api.openExternal(SITE)), action('Handbook', () => window.api.openExternal(`${SITE}/tree/main/docs`)), action('Report a problem', () => window.api.openExternal(`${SITE}/issues`))));
