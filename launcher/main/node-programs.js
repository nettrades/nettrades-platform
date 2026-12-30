// =============================================================================
// FILE: launcher/main/node-programs.js
// PURPOSE:
//   The programs with tools that the person adds for the assistant on this
//   computer (#646). The NODE keeps them and has the rules.
//
//   The page can add one, which starts nothing. Before it runs for the first
//   time, and again when it has changed, a window of the operating system
//   shows what exactly would start (ToolPrograms.startText). So nothing in the
//   page can start a program by itself, just as it can't choose a folder.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { dialog } = require('electron');
const { registerSafe, getWindow, logInfo } = require('./context');
const { nodeCall, withNodeError } = require('./node');
const { isName, startText } = require('../tool-programs');

const call = async (f) => withNodeError(await nodeCall(f));
const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const wrong = (error) => ({ success: false, error });

registerSafe('node-programs', () => call((c) => c.programs()));

registerSafe('node-program-put', (_, name, what) => {
    if (!isName(name)) return wrong('a name has small letters, digits, - and _, and at most 32 of them');
    if (!isObj(what)) return wrong('invalid program');
    const { command, args, settings } = what;
    return call((c) => c.programPut(name, { command, args, settings }));
});

registerSafe('node-program-remove', (_, name) => (isName(name) ? call((c) => c.programRemove(name)) : wrong('invalid name')));

registerSafe('node-program-check', (_, name) => (isName(name) ? call((c) => c.programCheck(name)) : wrong('invalid name')));

/** digest is of what the page has shown: the program, or its tools. */
registerSafe('node-program-approve', async (_, name, digest) => {
    if (!isName(name) || typeof digest !== 'string' || !digest) return wrong('invalid approval');
    const all = await call((c) => c.programs());
    if (!all.success) return all;
    const program = all.data.servers.find((s) => s.name === name);
    if (!program) return wrong('there is no program with this name any more');
    if (program.digest !== digest) return wrong('it isn\'t what was shown any more; look at it again');
    if (program.state === 'program') {
        const text = startText(program);
        if (!text) return wrong('its command is too long to be shown in one window. Put it in a script, and add that');
        const { response } = await dialog.showMessageBox(getWindow(), { type: 'warning', title: 'A program with tools', ...text, buttons: ['Don\'t allow', 'Allow and start'], defaultId: 0, cancelId: 0, noLink: true });
        if (response !== 1) return { success: true, cancelled: true };
        logInfo(`[node] the person allowed the program ${name}`);
    }
    return call((c) => c.programApprove(name, digest));
});

/** what: { on } and { tools: { name: 'off' | 'ask' | 'always' } }. */
registerSafe('node-program-use', (_, name, what) => {
    if (!isName(name) || !isObj(what)) return wrong('invalid choice');
    const { on, tools } = what;
    return call((c) => c.programUse(name, { on, tools }));
});
