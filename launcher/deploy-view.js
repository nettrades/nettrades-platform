// =============================================================================
// FILE: launcher/deploy-view.js
// PURPOSE:
//   Library, NETTRADES (#590), like a library of programs: what is installed on
//   this computer with one button that fits its state, its modules, the setups
//   to choose from, and what is planned. The texts come from
//   deploy/docker/catalogue.json. deploy-control.js finds out what is there
//   and runs the commands.
//
//   Each step first shows what it does and its exact command. Nothing starts
//   without the button below it. A new password (#905) has a step of its own,
//   because what it shows is kept nowhere.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, head */

(function (root) {
    'use strict';

    const CODE = 'https://github.com/nettrades/nettrades-platform';
    const MINUTES = 'It can take from a few minutes to half an hour, depending on the internet connection. You can go on working, but the Launcher has to stay open.';

    // What each step does, in a sentence, and its button.
    const STEPS = {
        continue: ['Finish the installation', 'The installation was interrupted. It goes on where it stopped.', 'Continue'],
        start: ['Start', 'Starts what is installed and waits until it answers.', 'Start'],
        check: ['Check', 'Checks every part and says how to fix what is wrong. It changes nothing.', 'Check now'],
        backup: ['Back up', 'Saves the databases, files and settings now, as every night.', 'Back up now'],
        restore: ['Restore a backup', 'Everything goes back to how it was at that time: what was added since then is lost. People have to wait some minutes.', 'Restore'],
        repair: ['Repair', 'Repeats the installation with the version that is here. The data, accounts and passwords stay. People have to wait some minutes.', 'Repair'],
        update: ['Update', 'Installs the newest version. The data, accounts and passwords stay. People have to wait some minutes.', 'Update'],
        add: ['Add', 'It is used as soon as it works. If it does not start, everything stays as it was.', 'Add'],
        remove: ['Turn off', 'Its data stays, so you can add it again later.', 'Turn off'],
    };

    const listen = {};
    let seen = null; // what the computer said last
    let request = null; // the step that is shown
    let place = null; // the element on the page
    let last = null; // what runs, or ran last

    const titleOf = ({ action, setup, module }) => {
        const found = seen && ((setup && setupOf(setup)) || (module && moduleOf(module)));
        return setup ? `Install: ${found ? found.name : 'NETTRADES'}` : module ? `${STEPS[action][0]}: ${found ? found.name : module}` : STEPS[action][0];
    };

    const link = (address, text) => h('button', { type: 'button', class: 'deploy-link', click: () => root.api.openExternal(address) }, text);
    const button = (text, click, main) => h('button', { type: 'button', class: `btn ${main ? 'btn-primary' : ''}`, click }, text);
    const setupOf = (id) => seen.catalogue.setups.find((s) => s.id === id);
    const moduleOf = (id) => seen.catalogue.modules.find((m) => m.id === id);

    const needsText = ({ memory_gb: memory, disk_gb: disk, cores, gpu }) => [
        memory && `${memory} GB memory`, disk && `${disk} GB disk`, cores && `${cores} cores`, gpu === 'nvidia' && 'NVIDIA graphics card',
    ].filter(Boolean).join(' · ');

    /** Shows a step below the library, and moves there. */
    function open(next) {
        request = next;
        draw();
        const step = place.querySelector('.deploy-step');
        step.scrollIntoView({ block: 'start' });
        step.querySelector('h3').focus();
    }

    // ── What is installed ───────────────────────────────────────────────────
    function library() {
        const { state, running, address, version } = seen;
        const word = state === 'unfinished' ? 'Not finished'
            : { running: 'Running', stopped: 'Not running', none: 'Not running', unknown: 'Installed' }[running];
        const main = state === 'unfinished' ? 'continue' : { stopped: 'start', none: 'start', running: 'open' }[running] || 'update';
        const does = (action) => () => (action === 'open' ? root.api.openExternal(`https://${address}/`) : open({ action }));
        const names = { open: 'Open', continue: 'Continue', start: 'Start', update: 'Update', check: 'Check', repair: 'Repair', backup: 'Back up' };
        const more = state === 'unfinished' ? ['repair'] : ['update', 'check', 'backup', 'repair'].filter((a) => a !== main);
        return h('section', { class: 'deploy-installed', 'aria-label': 'On this computer' },
            h('div', { class: 'deploy-title' },
                h('h3', {}, 'NETTRADES Coordinator'),
                h('span', { class: `deploy-chip ${running === 'running' && state === 'installed' ? 'good' : 'wait'}` }, word)),
            h('p', { class: 'deploy-hint' }, [address && `Address: ${address}`, version && `Version: ${version}`, `Folder: ${seen.folder}`].filter(Boolean).join(' · ')),
            state === 'installed' && running === 'unknown' && h('p', { class: 'deploy-hint' }, seen.modules
                ? 'Docker does not answer. After a first installation, sign out of this computer and in again.'
                : 'This is an older version, which cannot say how it is. Update it to see and change its modules here.'),
            h('div', { class: 'deploy-buttons' }, button(names[main], does(main), true), more.map((a) => button(names[a], does(a))),
                state === 'installed' && running !== 'stopped' && button('New password', () => open({ action: 'password' }))));
    }

    // For the only owner who forgot theirs, or somebody that they name. The
    // password is on this step only; "Close" or another tab ends it.
    function password() {
        const email = h('input', { id: 'deploy-email', type: 'email', spellcheck: 'false', autocomplete: 'off' });
        const phone = h('input', { type: 'checkbox' });
        const told = h('p', { class: 'deploy-refused', role: 'alert' });
        const close = (name) => button(name, () => { request = null; draw(); });
        const go = button('Give a new password', async () => {
            go.disabled = true;
            told.textContent = '';
            go.textContent = 'Working…';
            let r;
            try { r = await root.api.coordinatorNewPassword({ email: email.value, secondFactor: phone.checked }); } catch (e) { r = { error: e.message }; }
            if (!box.isConnected) return;
            if (!r.success) {
                go.disabled = false;
                go.textContent = 'Give a new password';
                told.textContent = r.error;
                return;
            }
            const secret = h('pre', { class: 'deploy-secret', tabindex: '-1' }, `E-mail:    ${r.email}\nPassword:  ${r.password}`);
            box.replaceChildren(
                h('h3', {}, 'The new password'), secret,
                h('p', {}, 'It is shown only now. At the next sign-in you choose your own, and this one ends.'),
                h('div', { class: 'deploy-buttons' }, close('Close')));
            secret.focus();
        }, true);
        const box = h('section', { class: 'deploy-step', 'aria-label': 'New password' },
            h('h3', { tabindex: '-1' }, 'New password'),
            h('p', {}, 'For somebody who can\'t sign in any more, for example when you run this Coordinator alone. The old password stops working, and every device of this person is signed out.'),
            h('div', { class: 'deploy-field' }, h('label', { for: 'deploy-email' }, 'E-mail address (you can leave this empty)'), email,
                h('p', { class: 'deploy-hint' }, 'Left empty, it is for the only owner.')),
            h('label', { class: 'deploy-tick' }, phone, h('span', {}, 'The phone with the codes is lost too', h('small', {}, 'This takes the second factor away. It can be set up again after the sign-in.'))),
            told,
            h('div', { class: 'deploy-buttons' }, go, close('Back')));
        return box;
    }

    function modules() {
        const words = { off: 'Off', running: 'On', stopped: 'On, but it does not run', unknown: 'On' };
        return h('section', { 'aria-label': 'Modules' },
            h('h3', {}, 'Modules'),
            h('p', { class: 'deploy-hint' }, 'Add what you need and turn off what you do not. The data of a module stays.'),
            h('ul', { class: 'deploy-modules' }, seen.modules.map((m) => h('li', {},
                h('div', {},
                    h('strong', {}, m.name), ' ', h('span', { class: `deploy-chip ${{ running: 'good', stopped: 'bad' }[m.state] || ''}` }, words[m.state]),
                    h('p', {}, m.on ? m.summary : m.without),
                    h('p', { class: 'deploy-hint' }, needsText(m.needs))),
                m.on && m.state !== 'stopped'
                    ? button('Turn off', () => open({ action: 'remove', module: m.id }))
                    : button(m.on ? 'Start' : 'Add', () => open({ action: 'add', module: m.id }))))));
    }

    function growing() {
        return h('section', { 'aria-label': 'Grow' },
            h('h3', {}, 'When you need more'),
            h('ul', { class: 'deploy-plain' },
                h('li', {}, h('strong', {}, 'More computers: '), 'they answer questions together with this one. ',
                    h('button', { type: 'button', class: 'deploy-link', click: () => root.switchTab('tokens') }, 'Make a token for a computer')),
                h('li', {}, h('strong', {}, 'AI servers in a data centre: '), 'they help when your computers are busy. ',
                    link(`${CODE}/blob/main/docs/developer/inference-providers.md`, 'How to add one'))));
    }

    // ── What can be installed ───────────────────────────────────────────────
    function setups() {
        // A computer has one Coordinator; with one, there is nothing to choose.
        const list = seen.catalogue.setups.filter((s) => seen.state === 'none' || !s.profile);
        return h('section', { 'aria-label': 'Setups' },
            h('h3', {}, seen.state === 'none' ? 'Choose what this computer is for' : 'Also here'),
            h('div', { class: 'deploy-cards' }, list.map((s) => h('article', { class: `deploy-card${s.recommended ? ' recommended' : ''}` },
                h('h4', {}, s.name, s.recommended && h('span', { class: 'deploy-chip good' }, 'Recommended')),
                h('p', { class: 'deploy-for' }, s.for),
                h('p', {}, s.summary),
                s.includes.length > 0 && h('ul', { class: 'deploy-ticks' }, s.includes.map((x) => h('li', {}, x))),
                h('p', { class: 'deploy-hint' }, needsText(s.needs)),
                !s.profile ? button('Open the chat', () => root.switchTab('chat'))
                    : h('button', { type: 'button', class: `btn ${s.recommended ? 'btn-primary' : 'btn-secondary'}`, 'aria-label': `Choose ${s.name}`, disabled: seen.missing ? '' : null,
                        click: () => open({ action: 'install', setup: s.id, modules: s.choose ? [...s.modules] : undefined }) }, 'Choose')))));
    }

    function planned() {
        return h('details', { class: 'deploy-planned' },
            h('summary', {}, 'Planned, not here yet'),
            h('ul', { class: 'deploy-plain' }, seen.catalogue.planned.map((p) => h('li', {},
                h('strong', {}, `${p.name}: `), p.summary, ' ',
                p.issue ? link(`${CODE}/issues/${p.issue}`, `Issue #${p.issue}`) : link(`${CODE}/blob/main/DECISIONS.md`, p.decision)))));
    }

    /** Asks Windows to install something; Windows asks for an administrator. */
    const fromWindows = (request) => async () => {
        const status = place.querySelector('.deploy-status');
        status.textContent = 'Windows installs it now. That can take some minutes.';
        const r = await root.api[request]();
        await look();
        place.querySelector('.deploy-status').textContent = r.success ? 'If nothing has changed here, restart Windows and look again.' : `It was not installed: ${r.error}`;
    };

    function elsewhere() {
        const windows = seen.host === 'windows';
        const texts = {
            wsl: ['A Coordinator needs Linux. Windows has it built in, under the name WSL. It has to be installed once.', button('Install WSL', fromWindows('installWSL'), true)],
            linux: windows
                ? ['WSL is there, but no Linux system in it.', button('Install Ubuntu', fromWindows('installUbuntu'), true)]
                : ['A Coordinator runs on Linux, for example on a small server in your network. On this computer you can use the NODE and connect it to a Coordinator.'],
            answer: ['This computer did not answer. Try "Look again".'],
        };
        return h('section', { class: 'deploy-installed' }, texts[seen.missing]);
    }

    // ── One step ────────────────────────────────────────────────────────────
    function field(name, label, props, hint) {
        const id = `deploy-${name}`;
        const box = h(props.rows ? 'textarea' : 'input', { id, spellcheck: 'false', autocomplete: 'off', ...props,
            input: (e) => { request[name] = e.target.value; show(); } });
        box.value = request[name] || '';
        return h('div', { class: 'deploy-field' }, h('label', { for: id }, label), box, hint && h('p', { class: 'deploy-hint' }, hint));
    }

    function choose(setup) {
        const box = (m) => {
            const tick = h('input', { type: 'checkbox', change: () => {
                request.modules = tick.checked ? [...request.modules, m.id] : request.modules.filter((x) => x !== m.id);
                show();
            } });
            tick.checked = request.modules.includes(m.id);
            return h('label', { class: 'deploy-tick' }, tick, h('span', {}, h('strong', {}, m.name), ` · ${needsText(m.needs)}`, h('small', {}, m.summary)));
        };
        const told = h('span', { class: 'deploy-hint', role: 'status' });
        return setup.choose && h('fieldset', {},
            h('legend', {}, 'Modules'), seen.catalogue.modules.map(box),
            h('div', { class: 'deploy-buttons' },
                button('Save this choice as a file', async () => {
                    const r = await root.api.deploySaveChoice(request.modules);
                    told.textContent = r.refused || (r.saved ? 'Saved.' : '');
                }),
                button('Load a choice', async () => {
                    const r = await root.api.deployLoadChoice();
                    if (r.modules) { request.modules = r.modules; draw(); } else told.textContent = r.refused || '';
                }), told));
    }

    function step() {
        const setup = request.action === 'install' && setupOf(request.setup);
        const module = request.module && moduleOf(request.module);
        const [title, text, go] = setup ? [setup.name, setup.summary, 'Install'] : STEPS[request.action];
        const asks = setup ? setup.asks : [];
        return h('section', { class: 'deploy-step', 'aria-label': title },
            h('h3', { tabindex: '-1' }, module ? `${title}: ${module.name}` : title),
            h('p', {}, text),
            request.backup && h('p', { class: 'deploy-hint' }, request.backup),
            setup && setup.before && h('p', { class: 'deploy-before' }, setup.before),
            asks.includes('domain') && field('address', 'Domain name', { placeholder: 'ai.example.org' }),
            asks.includes('address') && field('address', 'Web address (you can leave this empty)', { placeholder: '192.168.1.10 or ai.example.org' },
                'The name or the IP address that people type. Left empty, this computer uses its own address.'),
            asks.includes('coordinator') && field('coordinator', 'Address of the Coordinator', { placeholder: '192.168.1.10' }),
            asks.includes('token') && field('token', 'Enrolment token', { rows: '4', placeholder: 'It starts with nte2.' },
                'Made on the Coordinator: Administration, Tokens. It works once.'),
            setup && choose(setup),
            h('div', { class: 'deploy-plan', 'data-go': go }),
            setup && h('p', {}, link(`${CODE}/blob/main/${setup.docs}`, 'Read more')));
    }

    let asked = 0;
    /** The computer's fitness, the command and the buttons, for what is typed now. */
    async function show() {
        const box = place.querySelector('.deploy-plan');
        if (!box) return;
        const mine = ++asked;
        const back = button('Back', () => { request = null; draw(); });
        const p = await root.api.deployPlan(request);
        if (mine !== asked) return; // something newer was typed
        if (p.refused) {
            box.replaceChildren(h('p', { class: 'deploy-refused' }, p.refused), h('div', { class: 'deploy-buttons' }, back));
            return;
        }
        const tight = p.fits.some((f) => f.fit === 'tight');
        const anyway = h('input', { type: 'checkbox', change: () => { run.disabled = !anyway.checked; } });
        const copied = h('span', { class: 'deploy-hint', role: 'status' });
        const copy = button('Copy the command', async () => {
            try { await navigator.clipboard.writeText(p.text); copied.textContent = 'Copied.'; } catch (e) { copied.textContent = `Not copied: ${e.message}`; }
        }, p.how === 'copy');
        const run = button(box.dataset.go, go, true);
        run.disabled = !p.possible || tight;
        const token = p.text.includes('TOKEN_FILE');
        const marks = { yes: ['✓', 'enough'], tight: ['!', 'less than needed'], no: ['✗', 'missing'] };
        box.replaceChildren(...[
            p.fits.length && h('div', {},
                h('h4', {}, 'This computer'),
                h('ul', { class: 'deploy-fits' }, p.fits.map((f) => h('li', { class: f.fit },
                    h('span', { 'aria-hidden': 'true' }, marks[f.fit][0]), ` ${f.what}: ${f.has} (needs ${f.needs}) `, h('small', {}, marks[f.fit][1]))))),
            tight && p.possible && p.how !== 'copy' && h('label', { class: 'deploy-tick' }, anyway, h('span', {}, 'Try it all the same. It may be slow or stop.')),
            h('details', { open: p.how === 'copy' ? '' : null },
                h('summary', {}, 'The command'), h('pre', {}, p.text),
                token && h('p', { class: 'deploy-hint' }, 'TOKEN_FILE stands for a private file with the token. The Launcher makes it and deletes it afterwards. In a terminal you make it yourself.')),
            p.how === 'copy' && h('p', {}, 'Run this command in a terminal. It asks for your password there, because this computer has no window for it.'),
            p.how === 'window' && h('p', {}, 'A terminal window opens and asks for your password there. Come back when it has ended.'),
            p.how === 'here' && request.action === 'install' && h('p', { class: 'deploy-hint' }, `Your computer may ask for your password. The Launcher does not see it. ${MINUTES}`),
            h('div', { class: 'deploy-buttons' }, p.how !== 'copy' && run, copy, back, copied),
        ].filter(Boolean));
    }

    async function go() {
        const step = request;
        last = { running: true, lines: [], action: step.action, setup: step.setup, module: step.module, backup: step.backup, phase: null };
        request = null;
        draw();
        const r = await root.api.deployGo(step);
        if (r.refused || r.window) {
            last = null;
            await look();
            place.querySelector('.deploy-status').textContent = r.refused || 'It runs in its own window. Press "Look again" when it has ended.';
            return;
        }
        last = await root.api.deployStatus();
        await look();
    }

    // ── What runs ───────────────────────────────────────────────────────────
    const PHASES = [[0, 'Prepare the computer'], [1, 'Tools'], [2, 'Services'], [5, 'Monitoring'], [6, 'Models']];

    function running() {
        const { action, setup, module, phase, code, cancelled } = last;
        const name = titleOf(last);
        const again = { action: ['install', 'continue'].includes(action) && seen.state === 'unfinished' ? 'continue' : action, module, setup, ...(last.backup && { backup: last.backup }) };
        const result = last.running ? 'Working…' : cancelled ? (seen.state === 'none' ? 'Cancelled. To go on, choose the setup again.' : 'Cancelled. You can go on later; nothing is lost.')
            : code === 0 ? 'Done.' : 'It did not work. The last lines below say why.';
        const phased = phase && ['install', 'continue', 'repair', 'update'].includes(action);
        const text = h('pre', { class: 'deploy-lines', tabindex: '0', 'aria-label': 'Output' });
        text.textContent = last.lines.join('\n');
        return h('section', { class: 'deploy-run', 'aria-label': name },
            h('h3', {}, name),
            phased && h('ol', { class: 'deploy-phases' }, PHASES.map(([n, what]) => h('li', {
                class: n < phase.number || (code === 0 && !last.running) ? 'done' : n === phase.number ? 'now' : '',
                'aria-current': n === phase.number && last.running ? 'step' : null }, what))),
            h('p', { class: `deploy-result${!last.running && code !== 0 && !cancelled ? ' deploy-refused' : ''}`, role: 'status' }, result),
            !last.running && code === 0 && action === 'install' && seen.state === 'installed' && h('div', {},
                h('p', {}, 'Now sign in as the first administrator. This command, in a terminal, shows the address and a password that you change at once:'),
                h('pre', {}, `cd ${seen.folder} && ./scripts/nettrades first-sign-in`)),
            h('details', { open: last.running || code !== 0 ? '' : null }, h('summary', {}, 'Details'), text),
            h('div', { class: 'deploy-buttons' }, last.running
                ? button('Cancel', () => root.api.deployCancel())
                : [button('Close', () => { last = null; draw(); }, code === 0), code !== 0 && again.action !== 'install' && button('Try again', () => { last = null; open(again); }, true)]));
    }

    listen.event = async (event) => {
        if (!last || !last.running) return;
        if (event.line !== undefined) {
            const moved = JSON.stringify(event.phase) !== JSON.stringify(last.phase);
            last.lines.push(event.line);
            last.phase = event.phase;
            if (!place || !place.isConnected) return;
            if (moved) { draw(); }
            const box = place.querySelector('.deploy-lines');
            if (!box) return;
            // Follow the end, unless the person reads further up.
            const following = moved || box.scrollTop + box.clientHeight > box.scrollHeight - 40;
            if (!moved) box.append(`${box.textContent ? '\n' : ''}${event.line}`);
            if (following) box.scrollTop = box.scrollHeight;
        }
    };

    // ── The page ────────────────────────────────────────────────────────────
    function draw() {
        if (!place || !place.isConnected || !seen) return;
        const body = place.querySelector('.deploy-body');
        body.replaceChildren(...[
            last && running(),
            request && (request.action === 'password' ? password() : step()),
            !request && seen.missing && elsewhere(),
            !request && seen.state !== 'none' && library(),
            !request && seen.worker && h('section', { class: 'deploy-installed' }, h('h3', {}, 'GPU worker'), h('p', {}, 'This computer lends its graphics cards to a Coordinator.')),
            !request && seen.state === 'installed' && seen.modules && modules(),
            !request && seen.state === 'installed' && growing(),
            !request && !(last && last.running) && setups(),
            !request && planned(),
        ].filter(Boolean));
        // One thing at a time.
        if (last && last.running) for (const b of body.querySelectorAll(':scope > section:not(.deploy-run) .btn')) b.disabled = true;
        if (request) show();
    }

    async function look() {
        const status = place.querySelector('.deploy-status');
        status.textContent = 'Looking at this computer…';
        let answer;
        try { answer = await root.api.deployLook(); } catch (e) { answer = { error: e.message }; }
        if (!answer.catalogue) { status.textContent = `This computer could not be looked at: ${answer.error || 'no answer'}`; return; }
        // Something may have been started while this was looked up.
        const known = await root.api.deployStatus();
        last = last || known;
        seen = answer;
        status.textContent = '';
        draw();
    }

    function render() {
        place = h('div', { class: 'deploy-view' },
            head('NETTRADES', 'Install it, add what you need, and keep it up to date.', button('Look again', look)),
            h('p', { class: 'deploy-status', role: 'status' }),
            h('div', { class: 'deploy-body' }));
        if (!listen.on) { listen.on = true; root.api.onDeployEvent(listen.event); }
        // After the page has it.
        queueMicrotask(() => { draw(); look(); });
        return place;
    }

    /** Shows a step the next time that the screen is opened; one that runs is shown first. */
    function start(next) { if (!last || !last.running) request = next; }

    root.DeployView = Object.freeze({ render, start, titleOf });
}(window));
