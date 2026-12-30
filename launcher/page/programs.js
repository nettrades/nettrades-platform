// =============================================================================
// FILE: launcher/page/programs.js
// PURPOSE:
//   Settings, Programs with tools (#646): adding one, looking at what it would
//   start and which tools it has, and how each tool may be used. And "Use my
//   programs" above a chat with a model on this computer.
//
//   Everything a program says about itself is shown as its own words, and as
//   plain text. Letters that a screen doesn't show are written out.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, views, action, chip, empty, problem, ask, askFirst, reason, showToast, openDialog, closeDialog, page, toggle, switchTab, TextChanges, ToolPrograms */
/* exported Programs */

const Programs = (() => {
    const { reveal, revealName } = TextChanges;
    const USES = [['off', 'Off'], ['ask', 'Ask me each time'], ['always', 'Without asking']];
    const open = new Set(); // whose tools are unfolded

    /** What came back from a change; true when it was made. */
    async function done(r, again, words = '') {
        if (!r.success) showToast(`Not done: ${reason(r)}`, 'error', 9000);
        else if (words && !r.cancelled) showToast(words, 'success');
        await again();
        return r.success && !r.cancelled;
    }

    /** The command on one line, with quotes where a part has a space. */
    const commandOf = (p) => [p.command, ...p.args].map((w) => (/[\s"']/.test(w) || !w ? `"${revealName(w)}"` : revealName(w))).join(' ');

    /** One tool, in the words of the program. */
    function toolRow(p, t, again) {
        const parameters = Object.keys((t.parameters && t.parameters.properties) || {});
        const select = t.use && h('select', { 'aria-label': `How ${t.name} may be used`, change: async () => done(await ask('nodeProgramUse', p.name, { tools: { [t.name]: select.value } }), again) },
            USES.filter(([use]) => use !== 'always' || t.reads).map(([use, name]) => h('option', { value: use }, name)));
        if (select) select.value = t.use;
        return h('div', { class: 'row', 'data-tool': t.name }, h('div', { class: 'row-what' }, h('strong', {}, revealName(t.title || t.name)), t.title && h('span', { class: 'muted mono' }, ` ${revealName(t.name)}`),
            t.changed && chip('Changed', 'warn'), h('p', { class: 'tool-says' }, reveal(t.description) || 'It says nothing about itself.'),
            h('details', { open: !t.use && '' }, h('summary', {}, parameters.length ? `Takes ${parameters.map(revealName).join(', ')}` : 'Takes nothing'), h('pre', { class: 'mono tool-schema' }, reveal(JSON.stringify(t.parameters, null, 2))))), select);
    }

    function card(p, again) {
        const [word, kind, what] = ToolPrograms.stateOf(p);
        const waits = p.state === 'program' || (p.state === 'tools' && p.digest);
        const approve = p.state === 'program'
            ? action('Allow it to run…', async () => { if (await done(await ask('nodeProgramApprove', p.name, p.digest), again)) open.add(p.name); }, 'btn-primary', { 'data-does': 'allow' })
            : action(`Approve ${p.tools.length === 1 ? 'this tool' : `these ${p.tools.length} tools`}`, async () => done(await ask('nodeProgramApprove', p.name, p.digest), again, 'A model can use them now, and asks you each time'), 'btn-primary', { 'data-does': 'approve' });
        const look = p.state !== 'program' && p.state !== 'forbidden' && p.on;
        const tools = p.tools.length > 0 && h('details', { class: 'program-tools', open: (open.has(p.name) || p.state === 'tools') && '', toggle: (e) => { if (e.target === tools) open[tools.open ? 'add' : 'delete'](p.name); } },
            h('summary', {}, `${p.tools.length} ${p.tools.length === 1 ? 'tool' : 'tools'}`), h('div', { class: 'rows' }, p.tools.map((t) => toolRow(p, t, again))));
        return h('section', { class: 'card program', 'data-program': p.name },
            h('div', { class: 'card-head' }, h('h3', {}, p.name), chip(word, kind),
                p.state !== 'program' && p.state !== 'forbidden' && toggle(`Use ${p.name}`, p.on, async (on) => { const r = await ask('nodeProgramUse', p.name, { on }); await again(); return r.success ? '' : reason(r); })),
            h('p', { class: 'mono program-command' }, commandOf(p)),
            p.settings.length > 0 && h('p', { class: 'muted' }, `With the settings ${p.settings.map(revealName).join(', ')}. Their values are kept encrypted.`),
            what && h('p', { class: kind === 'bad' ? 'bad-text' : '' }, what),
            p.state === 'broken' && p.said && h('details', {}, h('summary', {}, 'What the program said'), h('pre', { class: 'mono tool-schema' }, reveal(p.said))),
            tools,
            h('div', { class: 'buttons' }, waits && approve,
                look && !waits && action(p.state === 'broken' ? 'Try again' : 'Look at its tools again', async () => done(await ask('nodeProgramCheck', p.name), again), '', { 'data-does': 'check' }),
                action('Remove', async () => {
                    if (await askFirst(`Remove ${p.name}?`, 'It is stopped, and its settings are deleted from this computer. The program itself stays where it is.', 'Remove it', 'btn-danger')) await done(await ask('nodeProgramRemove', p.name), again);
                }, '', { 'data-does': 'remove' })));
    }

    // ─── Adding one ──────────────────────────────────────────────────────────

    const field = (name, props, value = '') => { const el = h('input', { type: 'text', spellcheck: 'false', autocomplete: 'off', 'aria-label': name, ...props }); el.value = value; return el; };

    /** First what was pasted, then what was read from it, which can still be changed. */
    function add(taken, again) {
        const text = h('textarea', { id: 'program-text', rows: '7', spellcheck: 'false', autofocus: '', class: 'mono', 'aria-label': 'The command, or the block with mcpServers', placeholder: 'notes-server --folder /home/me/notes' });
        const wrong = h('p', { class: 'bad-text', role: 'alert' });
        const next = h('button', { type: 'button', class: 'btn btn-primary', id: 'program-read', click: () => {
            const { programs, error } = ToolPrograms.read(text.value);
            if (error) wrong.textContent = `This can't be read: ${error}.`; else check(programs);
        } }, 'Next');
        const box = openDialog([h('h2', {}, 'Add a program with tools'),
            h('p', {}, 'Such a program is an “MCP server”. Its instructions give a command to paste, or a block that begins with ', h('span', { class: 'mono' }, '"mcpServers"'), '. Paste either one here.'),
            text, wrong, h('p', { class: 'muted' }, 'Nothing starts yet. NETTRADES doesn\'t install programs: this one, and what it needs, has to be on this computer already.'),
            h('div', { class: 'buttons' }, next, h('button', { type: 'button', class: 'btn', click: closeDialog }, 'Cancel'))], { label: 'Add a program with tools', className: 'wide' });

        function check(programs) {
            const forms = programs.map((p) => ({ p, name: field('Name', { class: 'program-name', maxlength: '32' }, p.name),
                settings: Object.entries(p.settings).map(([k, v]) => [k, field(`The value of ${k}`, { type: 'password', 'data-setting': k }, v)]) }));
            const problems = h('p', { class: 'bad-text', role: 'alert' });
            const save = action('Add', async () => {
                const left = forms.filter((f) => !f.added); // after a mistake in one of several
                const names = left.map((f) => f.name.value.trim());
                const bad = names.find((n) => !ToolPrograms.isName(n));
                const twice = names.find((n, i) => taken.includes(n) || names.indexOf(n) !== i);
                if (bad !== undefined || twice) { problems.textContent = twice ? `There is a program “${twice}” already. Choose another name.` : 'A name has small letters, digits, - and _.'; return; }
                for (const [i, { p, settings }] of left.entries()) {
                    const r = await ask('nodeProgramPut', names[i], { command: p.command, args: p.args, settings: Object.fromEntries(settings.map(([k, el]) => [k, el.value])) });
                    if (!r.success) { problems.textContent = `“${names[i]}” isn't added: ${reason(r)}.`; await again(); return; }
                    taken.push(names[i]);
                    left[i].added = true;
                }
                closeDialog();
                await again();
            }, 'btn-primary', { id: 'program-save' });
            fill(box, h('h2', {}, forms.length === 1 ? 'Is this right?' : `Are these ${forms.length} right?`), forms.map(({ p, name, settings }) => h('div', { class: 'program-form' }, h('label', {}, 'Name', name),
                h('p', { class: 'mono program-command' }, commandOf(p)),
                settings.map(([k, el]) => h('label', {}, revealName(k), el)))),
            forms.some((f) => f.settings.length) && h('p', { class: 'muted' }, 'The values are encrypted on this computer, and only this program gets them.'),
            problems, h('div', { class: 'buttons' }, save, h('button', { type: 'button', class: 'btn', click: closeDialog }, 'Cancel')));
            forms[0].name.focus();
        }
    }

    views.programs = page('Programs with tools', 'Other programs on this computer that a model may use for you: a calendar, a database, a program of your company. You decide which, and see what each one does.', async (again) => {
        const r = await ask('nodePrograms');
        if (!r.success) return r.status === 404 ? [empty('plug', 'This NODE is too old for it', 'Update it first, in Settings, Updates.')] : [problem('The programs can\'t be shown now', reason(r), again)];
        const all = r.data.servers;
        const adds = () => action('Add a program…', () => add(all.map((p) => p.name), again), 'btn-primary', { id: 'program-add' });
        return all.length ? [h('div', { class: 'buttons' }, adds()), all.map((p) => card(p, again)), h('p', { class: 'muted' }, 'These programs run as you and aren\'t shut off from your files. A model uses one only where you turned on “Use my programs” above the chat.')]
            : [empty('plug', 'No programs yet', 'A model on this computer answers without them. With one, it can also look something up there or do something there, and asks you first.', adds())];
    });

    // ─── In the chat ─────────────────────────────────────────────────────────

    /** The switch above the chat. can(): whether the chosen model is made for this. */
    function control(can) {
        let wanted = false;
        let names = [];
        const box = h('input', { type: 'checkbox', id: 'chat-programs', change: () => { wanted = box.checked; look(); } });
        const which = action('', () => switchTab('programs'), 'btn-plain', { title: 'Which programs these are, and what they may do' });
        const el = h('span', { class: 'chat-files' }, h('label', { title: 'The model may use the programs that you added in Settings. It asks you before each use, except for what you allowed without asking.' }, 'Use my programs ', box), which);
        function draw() {
            el.hidden = !can() || !names.length;
            box.checked = wanted;
            which.hidden = !wanted;
            which.textContent = names.join(', ');
        }
        async function look() {
            const r = await ask('nodePrograms');
            names = r.success && r.data && Array.isArray(r.data.servers) ? r.data.servers.filter(ToolPrograms.usable).map((p) => p.name) : [];
            draw();
        }
        draw();
        look();
        return { el, draw, on: () => (wanted && can() ? names : []) };
    }

    return { control };
})();
