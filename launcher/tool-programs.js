// =============================================================================
// FILE: launcher/tool-programs.js
// PURPOSE:
//   Programs with tools for the assistant on this computer (MCP servers,
//   #646), in words: read() turns what such a program's instructions say to
//   paste into its command; startText() is what the person reads before it
//   starts for the first time; stateOf() is how it is now.
//
//   The NODE has the rules (nettrades-node/internal/agent/servers.go), and
//   starts nothing that the person hasn't approved.
//
//   index.html loads it as a plain script (ToolPrograms); the main process
//   and the tests load it through module.exports.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    const { revealName } = root.TextChanges || require('./text-changes');
    const NAME = /^[a-z0-9][a-z0-9_-]{0,31}$/;
    const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
    const isName = (v) => typeof v === 'string' && NAME.test(v) && !['nettrades', 'documents'].includes(v);

    /** Any text as a name that the NODE takes. */
    const nameFrom = (text) => {
        const name = String(text).toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^[-_]+/, '').slice(0, 32).replace(/[-_]+$/, '');
        return isName(name) ? name : 'program';
    };

    /** The words of a command. "..." and '...' keep one together; \ is an ordinary letter, as in C:\Tools. */
    function words(line) {
        const out = [];
        let word = null;
        let quote = '';
        for (const c of line) {
            if (quote) { if (c === quote) quote = ''; else word += c; } else if (c === '"' || c === '\'') { quote = c; word ??= ''; } else if (/\s/.test(c)) { if (word !== null) out.push(word); word = null; } else word = (word ?? '') + c;
        }
        if (quote) throw new Error(`a ${quote} is opened and never closed`);
        if (word !== null) out.push(word);
        return out;
    }

    /** "npx -y @somebody/notes@1.2.3" is about notes; "/opt/tools/notes.exe" too. */
    function about(command, args) {
        const last = (path) => path.split(/[/\\]/).filter(Boolean).pop() || '';
        const packed = args.find((a) => /^@?[\w.-]+(\/[\w.-]+)*([@:][\w.-]+)?$/.test(a) && /[/@:]/.test(a) && !/^[/.]/.test(a));
        return packed ? last(packed).replace(/[@:].*$/, '') : last(command).replace(/\.\w+$/, '');
    }

    function fromCommand(line) {
        const all = words(line);
        const settings = {};
        while (all.length && /^[A-Za-z_]\w*=/.test(all[0])) {
            const at = all[0].indexOf('=');
            settings[all[0].slice(0, at)] = all.shift().slice(at + 1);
        }
        if (!all.length) throw new Error('there is no command in it');
        const [command, ...args] = all;
        return [{ name: nameFrom(about(command, args)), command, args, settings }];
    }

    function fromJSON(text) {
        let all;
        try { all = JSON.parse(text); } catch (_) {
            // Often only the inner lines are copied.
            try { all = JSON.parse(`{${text.replace(/,\s*$/, '')}}`); } catch (e) { throw new Error(`the brackets or commas aren't right (${e.message})`); }
        }
        if (isObj(all)) all = [all.mcpServers, all.servers].find(isObj) || (typeof all.command === 'string' || all.url ? { [all.name || about(String(all.command || ''), [])]: all } : all);
        if (!isObj(all) || !Object.keys(all).length) throw new Error('there is no program in it');
        return Object.entries(all).map(([name, p]) => {
            if (!isObj(p) || typeof p.command !== 'string' || !p.command.trim()) {
                throw new Error(isObj(p) && (p.url || p.type === 'http' || p.type === 'sse') ? `“${name}” is on another computer; only programs on this one can be used` : `“${name}” has no command`);
            }
            const args = p.args ?? [];
            const settings = p.env ?? {};
            if (!Array.isArray(args) || !args.every((a) => typeof a === 'string')) throw new Error(`the args of “${name}” aren't a list of texts`);
            if (!isObj(settings) || !Object.values(settings).every((v) => typeof v === 'string')) throw new Error(`the env of “${name}” isn't a list of names and texts`);
            return { name: nameFrom(name), command: p.command.trim(), args, settings: { ...settings } };
        });
    }

    /** What was pasted, a command or a block of JSON: { programs } or { error }. */
    function read(text) {
        const t = String(text).trim();
        try {
            if (!t) throw new Error('nothing is there yet');
            if (/^[{"][\s\S]*:\s*[{["]/.test(t)) return { programs: fromJSON(t) };
            if (/[\r\n]/.test(t)) throw new Error('a command is one line');
            return { programs: fromCommand(t) };
        } catch (e) { return { error: e.message }; }
    }

    // What fits in a window of the operating system, with its buttons.
    const MOST_LINES = 24;
    const MOST = 1800;

    /** What the person has to know before a program starts for the first time; null when it doesn't fit in one window. */
    function startText(p) {
        const lines = [`File: ${revealName(p.program)}`, ...p.args.map((a, i) => `Argument ${i + 1}: ${revealName(a)}`)];
        if (p.settings.length) lines.push(`Settings: ${p.settings.map(revealName).join(', ')}`);
        if (lines.length > MOST_LINES || lines.join('\n').length > MOST) return null;
        const other = (p.elsewhere || []).map((a) => `“${revealName(a)}”`).join(', ');
        return {
            message: `Allow “${p.name}” to run on this computer?`,
            detail: [lines.join('\n'),
                other && `${other}: no file here has this name. If the program gets something from the internet by it, NETTRADES can't see what that is, or when it changes.`,
                'It runs as you, and can read and change what you can. Allow it only when you trust who made it. When the file or an argument changes, you are asked again.'].filter(Boolean).join('\n\n'),
        };
    }

    /** How a program is: [word, kind of chip, what to do]. */
    function stateOf(p) {
        const changed = p.tools.some((t) => t.changed);
        return {
            off: ['Off', '', ''],
            forbidden: ['Not allowed', 'warn', p.why],
            program: ['Waits for you', 'warn', p.why ? `${p.why[0].toUpperCase()}${p.why.slice(1)}. It doesn't run until you allow it again.` : 'It has never run. Look at the command, then allow it.'],
            tools: ['Waits for you', 'warn', changed ? 'Some of its tools aren\'t what you approved. Look at them again.' : p.digest ? 'These are its tools. A model can use them after you approved them.' : 'Look at its tools next.'],
            ready: ['Ready', 'good', ''],
            broken: ['Doesn\'t work', 'bad', p.why],
        }[p.state] || [String(p.state), '', p.why || ''];
    }

    /** Whether a chat can use it. */
    const usable = (p) => p.state === 'ready' && p.tools.some((t) => t.use === 'ask' || t.use === 'always');

    const api = { isName, read, startText, stateOf, usable };
    root.ToolPrograms = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
