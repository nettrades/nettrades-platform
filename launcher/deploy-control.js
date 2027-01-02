// =============================================================================
// FILE: launcher/deploy-control.js
// PURPOSE:
//   What the Deploy tab does (#590): look at this computer and at what is
//   installed on it, say which command a choice means, and run that command.
//   deploy-view.js shows it; the main process connects the two.
//
//   What there is to choose from stands in deploy/docker/catalogue.json, the
//   list that the installer reads as well. A choice becomes one command of the
//   platform's own scripts, scripts/nettrades-setup.sh or scripts/nettrades.
//   The person sees exactly the text that runs, and can run it in a terminal
//   instead. Nothing here reads .env.
//
//   What only asks or takes a moment, such as the list of the containers, runs
//   without that: inside(words) starts a program in the folder of the platform.
//   Services and backups use it, so they find an installation as this does.
//
//   newPassword() is for the only owner of a Coordinator who can't sign in any
//   more (#905). The password goes to the page that asked and nowhere else: not
//   into the lines of a run, which are kept, and not into the log.
//
//   Every word of a command is either fixed here or checked by a pattern, and
//   quoted for the shell. An enrolment token is never a word of a command: it
//   goes into a private file, which is deleted afterwards.
//
//   On Windows a Coordinator runs in WSL, so everything here runs there,
//   through wsl.exe. Three ways to run, by what the computer offers:
//     here     in the tab. The password for installing programs is asked for
//              by a window of the desktop (scripts/ask-password.sh)
//     window   in a terminal window of its own (Windows)
//     copy     the person copies the command into a terminal
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { validateWorkerInstall } = require('./worker-install');

const SOURCE = 'https://github.com/nettrades/nettrades-platform.git';
const FOLDER = 'nettrades-platform'; // in the person's home folder
const SETUP = './scripts/nettrades-setup.sh';
const CLI = './scripts/nettrades';
const MOST_LINES = 5000;
const LOOK_MS = 60_000;
const STOP_MS = 15_000;
const AGAIN_MS = 5_000;
const INSIDE_MS = 15 * 60_000;
// An address, as src/core/new_password.py looks it up. It never starts with a
// dash, so it can't be taken for an option.
const EMAIL = /^(?=.{3,254}$)[^\s@-][^\s@]*@[^\s@]+$/;
const CTRL_C = '\u0003';

const HOST = /^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$/;
// A backup is named by its file alone; it is always in the usual folder.
const BACKUP = /^nettrades-backup-[A-Za-z0-9._-]{1,100}\.tar\.gz(\.gpg)?$/;
const BACKUPS = '~/.nettrades/backups';
const IPV4 = /^\d{1,3}(\.\d{1,3}){3}$/;

/** Nothing was done; the message says why, for a person. */
class Refused extends Error {}

/** A word for the shell, exactly as it is. */
const quote = (word) => (/^[A-Za-z0-9@%+=:,./_~-]+$/.test(word) ? word : `'${word.replaceAll("'", "'\\''")}'`);
const line = (words) => words.map(quote).join(' ');

// Asked of the computer in one go: lines "name=value". The arguments are the
// folders where the platform may be. A Coordinator that is there already is
// found by its containers, wherever its folder is.
const LOOK = `
say() { printf '%s=%s\\n' "$1" "$2"; }
say memory_kb "$(sed -n 's/^MemTotal: *\\([0-9]*\\).*/\\1/p' /proc/meminfo)"
say cores "$(nproc)"
for d in /var/lib/docker /var/lib /; do
  free=$(df -Pk "$d" 2>/dev/null | awk 'NR==2 {print $4}'); [ -n "$free" ] && break
done
say disk_kb "$free"
command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null \\
  | while read -r gpu; do say gpu "$gpu"; done
for p in git python3 script docker; do command -v $p >/dev/null && say has $p; done
sudo -n true 2>/dev/null && say sudo free
[ "$(id -u)" = 0 ] && say sudo free
[ -n "$DISPLAY$WAYLAND_DISPLAY" ] && for p in zenity kdialog ssh-askpass; do
  command -v $p >/dev/null && say window $p && break
done
there=$(docker ps -a --filter label=com.docker.compose.service=langgraph-server \\
  --format '{{.Label "com.docker.compose.project.working_dir"}}' 2>/dev/null | head -1)
[ -n "$there" ] && set -- "\${there%/deploy/docker}" "$@"
for d in "$@"; do
  case $d in "~/"*) d=$HOME/\${d#??} ;; esac
  [ -f "$d/scripts/nettrades-setup.sh" ] && [ -d "$d/scripts/lib" ] || continue
  cd "$d" || continue
  say folder "$d"
  [ -f deploy/docker/.env ] && say env yes
  for n in 0 1 2; do [ -f .phase-$n-complete ] && say phase $n; done
  [ -e .git ] && say checkout yes
  [ -x scripts/ask-password.sh ] && say asks yes
  say version "$(cat VERSION 2>/dev/null || git describe --tags --always 2>/dev/null)"
  [ -f deploy/docker/catalogue.json ] && say catalogue "$(tr -d '\\n' < deploy/docker/catalogue.json)"
  [ -f deploy/docker/.env ] && grep -q overview scripts/modules.py 2>/dev/null \\
    && say overview "$(python3 scripts/modules.py overview 2>/dev/null)"
  break
done
true
`;

/** The answer of LOOK as an object; a name that comes more than once is a list. */
function read(text) {
    const lists = { gpu: [], has: [], phase: [] };
    const found = {};
    for (const [, name, value] of text.matchAll(/^([a-z0-9_]+)=(.*)$/gm)) {
        if (name in lists) lists[name].push(value);
        else found[name] = value;
    }
    const json = (name) => { try { return JSON.parse(found[name]); } catch { return null; } };
    const overview = json('overview');
    // .env holds the choice of modules and the address. Before it is there, an
    // installation that stopped is chosen again; what was done is not repeated.
    // Phase 2 also ends the installation of a GPU worker, which has no .env.
    const state = !found.env ? 'none' : lists.phase.includes('2') ? 'installed' : 'unfinished';
    return {
        folder: found.folder || null,
        state,
        worker: !found.env && lists.phase.includes('2'),
        version: found.version || '',
        checkout: !!found.checkout,
        running: overview ? overview.state : 'unknown',
        address: overview ? overview.address : '',
        modules: overview ? overview.modules : null,
        catalogue: json('catalogue'),
        computer: {
            memory_gb: Number(found.memory_kb || 0) / 1024 ** 2,
            disk_gb: Number(found.disk_kb || 0) / 1024 ** 2,
            cores: Number(found.cores || 0),
            gpus: lists.gpu,
            programs: lists.has,
        },
        sudo: found.sudo === 'free',
        window: !!found.window && (!found.folder || !!found.asks),
    };
}

const find = (list, id, what) => {
    const found = list.find((x) => x.id === id);
    if (!found) throw new Refused(`There is no ${what} "${String(id).slice(0, 40)}".`);
    return found;
};

/** The modules of a setup, or those that the person chose. */
function chosen(catalogue, setup, modules) {
    if (!setup.choose || !modules) return setup.modules || [];
    const names = catalogue.modules.map((m) => m.id);
    for (const name of modules) find(catalogue.modules, name, 'module');
    if (!modules.length) throw new Refused('Choose at least one module. You can turn it off again later.');
    return names.filter((name) => modules.includes(name));
}

function address(setup, text) {
    const host = String(text || '').trim().toLowerCase();
    const needed = setup.asks.includes('domain');
    if (!host) {
        if (needed) throw new Refused('Enter the domain name, for example ai.example.org.');
        return null;
    }
    if (!HOST.test(host) || (IPV4.test(host) && host.split('.').some((n) => n > 255))) {
        throw new Refused(`"${host.slice(0, 80)}" isn't a domain name or an IP address. Leave out https:// and what comes after the name.`);
    }
    if (needed && (IPV4.test(host) || !host.includes('.'))) {
        throw new Refused('A public website needs a domain name, for example ai.example.org.');
    }
    return host;
}

/**
 * The command for a request, { action, setup, module, modules, address,
 * coordinator, token, backup }: its text, and whether it needs the token file.
 * Throws Refused.
 */
function command(catalogue, seen, request) {
    const { action } = request;
    const home = seen.folder;
    const inside = (...commands) => {
        const get = home ? [['cd', home]] : [['git', 'clone', SOURCE, FOLDER], ['cd', FOLDER]];
        return [...get, ...commands].map(line).join(' && ');
    };

    if (action === 'install') {
        const setup = find(catalogue.setups, request.setup, 'setup');
        if (setup.state !== 'available' || !setup.profile) throw new Refused(`${setup.name} can't be installed here.`);
        const args = [SETUP, setup.profile, '--auto'];
        if (setup.profile === 'node') {
            const wrong = validateWorkerInstall({ coordinator: request.coordinator, token: request.token });
            if (wrong) throw new Refused(wrong);
            if (seen.state !== 'none') throw new Refused('This computer has a Coordinator, which uses its graphics cards already.');
            args.push(`--hub-host=${request.coordinator}`, '--token-file=TOKEN_FILE');
            if (seen.worker) args.push('--force');
            return { text: inside(args), token: true };
        }
        if (seen.state !== 'none') throw new Refused('There is a Coordinator on this computer already.');
        args.push(`--modules=${chosen(catalogue, setup, request.modules).join(',')}`);
        const host = address(setup, request.address);
        if (host) args.push(`--domain=${host}`);
        if (setup.production) args.push('--production');
        return { text: inside(args) };
    }

    if (!home || seen.state === 'none') throw new Refused('Nothing is installed on this computer yet.');
    switch (action) {
        case 'continue': return { text: inside([SETUP, 'coordinator', '--auto']) };
        case 'start': return { text: inside([CLI, 'start']) };
        case 'check': return { text: inside([CLI, 'doctor']) };
        case 'backup': return { text: inside([CLI, 'backup']) };
        case 'restore':
            if (typeof request.backup !== 'string' || !BACKUP.test(request.backup)) throw new Refused("That isn't the name of a backup.");
            return { text: inside(['./scripts/restore.sh', `${BACKUPS}/${request.backup}`, '--auto']) };
        case 'repair': return { text: inside([SETUP, 'coordinator', '--force', '--auto']) };
        case 'update': return {
            text: seen.checkout
                ? inside(['git', 'pull', '--ff-only'], [SETUP, 'coordinator', '--upgrade', '--auto'])
                : inside([CLI, 'upgrade']),
        };
        case 'add':
        case 'remove': return { text: inside([CLI, 'modules', action, find(catalogue.modules, request.module, 'module').id]) };
        default: throw new Refused('The Launcher does not know this step.');
    }
}

// A computer sold with 16 GB reports a little less.
const NEARLY = 0.9;

/**
 * What a setup needs, beside what this computer has: [{ what, needs, has,
 * fit }], fit being "yes", "tight" (it can be tried) or "no".
 */
function fits(setup, seen) {
    const { computer } = seen;
    const needs = setup.needs || {};
    const rows = [];
    const add = (what, needed, has, fit) => rows.push({ what, needs: needed, has, fit });
    const amount = (what, unit, needed, has) => {
        if (needed) add(what, `${needed}${unit}`, `${Math.floor(has * 10) / 10}${unit}`, has >= needed * NEARLY ? 'yes' : 'tight');
    };
    amount('Memory', ' GB', needs.memory_gb, computer.memory_gb);
    amount('Free disk space', ' GB', needs.disk_gb, computer.disk_gb);
    amount('Processor cores', '', needs.cores, computer.cores);
    if (needs.gpu === 'nvidia') {
        add('Graphics card', 'NVIDIA', computer.gpus.join('; ') || 'none found', computer.gpus.length ? 'yes' : 'no');
    }
    const programs = seen.folder ? ['python3'] : ['git', 'python3'];
    for (const program of programs.filter((p) => !computer.programs.includes(p))) {
        add(program, 'installed', `missing. In a terminal: sudo apt install ${program}`, 'no');
    }
    return rows;
}

/** The names of the WSL systems in the answer of wsl.exe --list --quiet; the one to use comes first. */
function systems(text) {
    const names = text.replaceAll('\0', '').replace(/^\uFEFF/, '').split(/\r?\n/).map((n) => n.trim())
        .filter((n) => /^[A-Za-z0-9][A-Za-z0-9._ -]*$/.test(n) && !/^(docker|rancher)-desktop/.test(n));
    return [...names.filter((n) => /^ubuntu/i.test(n)), ...names.filter((n) => !/^ubuntu/i.test(n))];
}

/** Lines for people: no colours, and of a line that is written over only its last state. */
function clean(text) {
    // eslint-disable-next-line no-control-regex
    return text.replace(/\u001b\[[0-9;?]*[A-Za-z]|\u001b\][^\u0007]*\u0007/g, '').split('\r').filter(Boolean).at(-1) || '';
}

const PHASE = /^\s*Phase (\d) — (.+?)\s*$/;

/**
 * deps: { platform, spawn, home, root (a checkout that this Launcher runs
 * from, or null), shipped() (the catalogue that came with the Launcher),
 * send(event) }
 */
function createDeploy(deps) {
    const { platform, spawn, send } = deps;
    let system = null; // the WSL system, on Windows
    let folder = null; // the platform's, once it was found
    let run = null; // what runs now, or what ran last

    const outside = (program, args, options) => spawn(program, args, { cwd: deps.home, shell: false, windowsHide: true, ...options });
    const start = (words, options = {}) => (platform === 'win32'
        ? outside('wsl.exe', ['-d', system, '--cd', '~', '--exec', ...words], options)
        : outside(words[0], words.slice(1), options));

    /** The output of a command that ends by itself; null when it can't. */
    const answer = (child, input = '') => new Promise((resolve) => {
        let out = '';
        const late = setTimeout(() => child.kill(), LOOK_MS);
        const end = (value) => { clearTimeout(late); resolve(value); };
        child.stdout.on('data', (data) => { out += data; });
        child.stderr.on('data', () => {});
        child.stdin.on('error', () => {});
        child.on('error', () => end(null));
        child.on('close', (code) => end(code === 0 ? out : null));
        child.stdin.end(input);
    });

    async function look() {
        const shipped = deps.shipped();
        const elsewhere = { catalogue: shipped, state: 'none', folder: null, modules: null };
        if (platform === 'win32') {
            const list = await answer(outside('wsl.exe', ['--list', '--quiet'], {}));
            if (list === null) return { ...elsewhere, host: 'windows', missing: 'wsl' };
            [system] = systems(list);
            if (!system) return { ...elsewhere, host: 'windows', missing: 'linux' };
        } else if (platform !== 'linux') {
            return { ...elsewhere, host: 'other', missing: 'linux' };
        }
        const folders = [platform === 'linux' && deps.root, `~/${FOLDER}`].filter(Boolean);
        const text = await answer(start(['sh', '-s', '--', ...folders]), LOOK);
        if (text === null) return { ...elsewhere, host: platform === 'win32' ? 'windows' : 'linux', missing: 'answer' };
        const seen = read(text);
        folder = seen.folder;
        const here = (seen.sudo || seen.window) && seen.computer.programs.includes('script');
        return {
            ...seen,
            catalogue: seen.catalogue || shipped,
            host: platform === 'win32' ? 'windows' : 'linux',
            how: here ? 'here' : platform === 'win32' ? 'window' : 'copy',
        };
    }

    /**
     * Runs a program in the folder of the platform until it ends:
     * { code, out, err }. The words are the caller's own or checked by it;
     * no shell reads them.
     */
    async function inside(words) {
        if (!folder) await look();
        if (!folder) return { code: -1, out: '', err: 'There is no Coordinator on this computer.' };
        // Through bash: a copy on some drives has lost the mark that lets
        // a script start by itself.
        const child = start(['sh', '-c', 'cd "$0" && exec "$@"', folder, ...(/^\.\/scripts\//.test(words[0]) ? ['bash', ...words] : words)]);
        return new Promise((resolve) => {
            const said = { out: '', err: '' };
            const late = setTimeout(() => child.kill(), INSIDE_MS);
            const end = (code) => { clearTimeout(late); resolve({ code, ...said }); };
            child.stdout.setEncoding('utf8').on('data', (data) => { said.out += data; });
            child.stderr.setEncoding('utf8').on('data', (data) => { said.err += data; });
            child.on('error', (e) => { said.err += e.message; end(-1); });
            child.on('close', end);
            child.stdin.on('error', () => {});
            child.stdin.end();
        });
    }

    /**
     * A new first password from `nettrades new-password`: { success, email,
     * password } or { success: false, error }. Without an address it is for
     * the only owner. Nobody is asked here: the page has asked already.
     */
    async function newPassword(request) {
        const { email, secondFactor } = request || {};
        const address = String(email || '').trim();
        if (address && !EMAIL.test(address)) return { success: false, error: "That isn't an e-mail address." };
        const r = await inside([CLI, 'new-password', ...(address ? [address] : []), ...(secondFactor === true ? ['--second-factor'] : []), '--yes']);
        const said = (name) => new RegExp(`^${name}:\\s+(\\S.*)$`, 'm').exec(r.out)?.[1].trim();
        const [who, password] = [said('E-mail'), said('Password')];
        if (r.code === 0 && who && password) return { success: true, email: who, password };
        if (/^Usage: nettrades/m.test(r.out)) return { success: false, error: 'This Coordinator is an older version, which cannot do that yet. Update it first.' };
        return { success: false, error: r.err.split('\n').map(clean).join('\n').trim() || 'The Coordinator gave no password. Is it running? Then try again.' };
    }

    /** What a request would do: { text, how, fits } or { refused }. */
    function plan(seen, request) {
        try {
            if (seen.missing) throw new Refused('A Coordinator needs Linux on this computer.');
            const { text } = command(seen.catalogue, seen, request);
            const setup = request.action === 'install' && find(seen.catalogue.setups, request.setup, 'setup');
            const rows = setup ? fits(setup, seen) : [];
            return { text, how: seen.how, fits: rows, possible: !rows.some((r) => r.fit === 'no') };
        } catch (e) {
            if (e instanceof Refused) return { refused: e.message };
            throw e;
        }
    }

    function note(text) {
        const phase = PHASE.exec(text);
        if (phase) run.phase = { number: Number(phase[1]), name: phase[2] };
        run.lines.push(text);
        if (run.lines.length > MOST_LINES) run.lines.splice(0, run.lines.length - MOST_LINES);
        send({ line: text, phase: run.phase });
    }

    const status = () => run && {
        running: !run.end, cancelled: run.cancelled, code: run.end ? run.end.code : null,
        action: run.request.action, setup: run.request.setup || null, module: run.request.module || null, backup: run.request.backup || null,
        lines: run.lines, phase: run.phase, text: run.text,
    };

    async function go(request) {
        if (run && !run.end) return { refused: 'Something runs already. Wait until it has ended, or cancel it.' };
        // The token stays out of what is remembered and shown.
        const { token, ...shown } = request;
        const mine = { request: shown, lines: [], phase: null, end: null, cancelled: false, text: '', child: null };
        run = mine;
        const stop = (refused) => { mine.end = { code: null }; run = null; return { refused }; };
        const seen = await look();
        const planned = plan(seen, request);
        if (planned.refused) return stop(planned.refused);
        if (!planned.possible) return stop('This computer lacks something that is needed; the list says what.');
        let { text } = planned;
        let file = null;
        if (text.includes('TOKEN_FILE')) {
            const made = await answer(start(['sh', '-c', 'umask 077; f=$(mktemp) && cat > "$f" && printf %s "$f"']), `${token}\n`);
            if (!made || !/^\/[A-Za-z0-9._/-]+$/.test(made)) return stop('The token could not be written to a private file.');
            file = made;
            text = text.replace('TOKEN_FILE', file);
        }
        mine.text = text;

        if (seen.how === 'window') {
            // The person sees it run there, and the tab looks again afterwards.
            // cmd.exe gets one line; nothing in it is special to cmd.exe,
            // because each word was checked.
            const tail = file ? `; rm -f ${file}` : '';
            if (/["%^!&<>|]/.test(text.replaceAll(' && ', ' '))) return stop('Run this command in a terminal: the name of a folder in it has special characters.');
            const inner = `${text}${tail}; echo; read -rp 'Press Enter to close this window. '`;
            outside('cmd.exe', ['/d', '/s', '/c', `"start "NETTRADES" wsl.exe -d "${system}" --cd ~ --exec bash -c "${inner}""`],
                { windowsVerbatimArguments: true, stdio: 'ignore' });
            mine.end = { code: null };
            run = null;
            return { window: true };
        }
        if (seen.how !== 'here') return stop('Copy the command into a terminal. This computer has no window that could ask for your password.');

        // script(1) gives the installer a terminal of its own, so that sudo
        // asks for the password once, and Ctrl+C reaches all it started.
        // Docker writes each line once instead of drawing a table again and again.
        const words = ['env', 'TERM=dumb', 'SHELL=/bin/bash', 'NETTRADES_ASK_WINDOW=1',
            'COMPOSE_PROGRESS=plain', 'BUILDKIT_PROGRESS=plain', 'script', '-qefc', text, '/dev/null'];
        mine.child = start(words);
        const { child } = mine;
        let rest = '';
        const take = (data) => {
            const parts = (rest + data).split('\n');
            rest = parts.pop();
            for (const part of parts) note(clean(part.replace(/\r$/, '')));
        };
        child.stdout.setEncoding('utf8');
        child.stderr.setEncoding('utf8');
        child.stdout.on('data', take);
        child.stderr.on('data', take);
        child.stdin.on('error', () => {});
        const code = await new Promise((resolve) => {
            child.on('error', () => resolve(-1));
            child.on('close', resolve);
        });
        if (rest) note(clean(rest));
        if (file) await answer(start(['rm', '-f', file]));
        mine.end = { code };
        send({ end: true });
        return { code, cancelled: mine.cancelled };
    }

    function cancel() {
        if (!run || run.end || !run.child) return false;
        run.cancelled = true;
        const { child } = run;
        child.stdin.write(CTRL_C);
        // bash goes on when the program that it waited for ended normally in
        // spite of the Ctrl+C. So, like a person, press it again.
        const again = setInterval(() => child.stdin.write(CTRL_C), AGAIN_MS);
        const force = setTimeout(() => child.kill(), STOP_MS);
        child.once('exit', () => { clearInterval(again); clearTimeout(force); });
        return true;
    }

    return { look, plan, go, cancel, status, inside, newPassword };
}

/** A choice of modules as a file, for another computer. The address isn't in it: each computer has its own. */
const asFile = (modules) => `${JSON.stringify({ nettrades: 'modules', version: 1, modules }, null, 2)}\n`;

/** The modules in such a file. Throws Refused. */
function fromFile(text, catalogue) {
    let file;
    try { file = JSON.parse(text); } catch { file = null; }
    if (!file || file.nettrades !== 'modules' || file.version !== 1 || !Array.isArray(file.modules)) {
        throw new Refused("This file isn't a saved choice of modules.");
    }
    return chosen(catalogue, { choose: true }, file.modules.map(String));
}

module.exports = { createDeploy, command, fits, read, systems, clean, quote, asFile, fromFile, Refused, LOOK };
