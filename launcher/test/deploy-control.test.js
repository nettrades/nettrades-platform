'use strict';
// The Deploy tab's main-process part (#590): what a choice means as a
// command, what this computer lacks, and running it. The commands are also
// given to the platform's real installer, which checks them and stops there.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn, spawnSync } = require('node:child_process');
const { EventEmitter } = require('node:events');
const c = require('../deploy-control');

const ROOT = path.join(__dirname, '..', '..');
const read = (...name) => fs.readFileSync(path.join(ROOT, ...name), 'utf8');
const CATALOGUE = JSON.parse(read('deploy', 'docker', 'catalogue.json'));
const TOKEN = `nte2.${'a'.repeat(43)}.${'B'.repeat(600)}`;
const COMPUTER = { memory_gb: 31.3, disk_gb: 500, cores: 8, gpus: ['NVIDIA A, 24576 MiB'], programs: ['git', 'python3', 'script', 'docker'] };
const NEW = { state: 'none', folder: null, worker: false, computer: COMPUTER };
const HAS = { ...NEW, state: 'installed', folder: '/home/a/nettrades-platform', checkout: true };
const FORM = { address: 'ai.example.org', coordinator: '10.0.0.2', token: TOKEN };
const text = (seen, request) => c.command(CATALOGUE, seen, request).text;

test('every setup becomes a command that the installer accepts', () => {
    // The part of the installer that reads and checks its options; what comes
    // after it would change this computer.
    const setup = read('scripts', 'nettrades-setup.sh');
    const end = setup.indexOf('\ncheck_options\n');
    assert.ok(end > 0);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-deploy-'));
    fs.symlinkSync(path.join(ROOT, 'deploy'), path.join(dir, 'deploy'));
    fs.cpSync(path.join(ROOT, 'scripts'), path.join(dir, 'scripts'), { recursive: true, filter: (f) => !f.includes('__pycache__') });
    fs.writeFileSync(path.join(dir, 'scripts', 'nettrades-setup.sh'), `${setup.slice(0, end)}\ncheck_options\necho "accepted: $PROFILE"\nexit 0\n`);
    const accepts = (command) => spawnSync('bash', ['-c', command.split(' && ').at(-1)], { cwd: dir, encoding: 'utf8' });
    let tried = 0;
    for (const s of CATALOGUE.setups.filter((x) => x.profile)) {
        const r = accepts(text(NEW, { action: 'install', setup: s.id, ...FORM }));
        assert.strictEqual(r.status, 0, `${s.id}: ${r.stdout}${r.stderr}`);
        assert.match(r.stdout, new RegExp(`accepted: ${s.profile}$`, 'm'));
        tried += 1;
    }
    assert.ok(tried >= 5);
    for (const action of ['continue', 'repair', 'update']) {
        assert.strictEqual(accepts(text(HAS, { action })).status, 0, action);
    }
    assert.notStrictEqual(accepts('./scripts/nettrades-setup.sh sovereign --auto').status, 0, 'the check itself refuses');
    fs.rmSync(dir, { recursive: true });
});

test('every other step is one of the nettrades command', () => {
    const cli = read('scripts', 'nettrades');
    for (const request of [{ action: 'start' }, { action: 'check' }, { action: 'backup' }, { action: 'add', module: 'speech' }, { action: 'remove', module: 'speech' }]) {
        const [, verb] = text(HAS, request).match(/&& \.\/scripts\/nettrades (\w+)/);
        assert.match(cli, new RegExp(`^    ${verb}\\)$`, 'm'), verb);
    }
});

test('what is planned, or not there, cannot be installed', () => {
    for (const p of CATALOGUE.planned) {
        for (const request of [{ action: 'install', setup: p.id, ...FORM }]) {
            assert.throws(() => text(NEW, request), c.Refused, p.id);
        }
        assert.throws(() => text(HAS, { action: 'add', module: p.id }), c.Refused, p.id);
        assert.throws(() => text(NEW, { action: 'install', setup: 'custom', modules: [p.id] }), c.Refused, p.id);
    }
    assert.throws(() => text(NEW, { action: 'install', setup: 'node' }), c.Refused);
    assert.throws(() => text(HAS, { action: 'format' }), c.Refused);
    assert.throws(() => text(HAS, { action: 'install', setup: 'box' }), /Coordinator on this computer already/);
    assert.throws(() => text(NEW, { action: 'update' }), /Nothing is installed/);
});

test('a new computer gets the platform first; the website needs a domain name', () => {
    assert.strictEqual(text(NEW, { action: 'install', setup: 'box' }),
        'git clone https://github.com/nettrades/nettrades-platform.git nettrades-platform && cd nettrades-platform'
        + ' && ./scripts/nettrades-setup.sh coordinator --auto --modules=models,documents,speech,monitoring,cluster');
    const site = text({ ...NEW, folder: '/home/a b/it\'s' }, { action: 'install', setup: 'website', address: ' AI.example.org ' });
    assert.ok(site.startsWith("cd '/home/a b/it'\\''s' && "), site);
    assert.ok(site.endsWith(' --domain=ai.example.org --production'), site);
    for (const address of ['', '10.0.0.1', 'localhost']) {
        assert.throws(() => text(NEW, { action: 'install', setup: 'website', address }), c.Refused, address);
    }
    assert.strictEqual(text(NEW, { action: 'install', setup: 'custom', modules: ['monitoring', 'models'] }).split('--modules=')[1], 'models,monitoring');
    assert.throws(() => text(NEW, { action: 'install', setup: 'custom', modules: [] }), /at least one/);
});

test('nothing that is typed becomes part of the command line', () => {
    for (const bad of ['a;reboot', '$(id)', 'a b', '-x', 'https://a.org', 'a.org/x', "a'b", '999.1.1.1', 'a..b', 'a`b`', 'a\nb']) {
        assert.throws(() => text(NEW, { action: 'install', setup: 'box', address: bad }), c.Refused, bad);
        assert.throws(() => text(NEW, { action: 'install', setup: 'worker', coordinator: bad.replace('https://a.org', 'h;x').replace('999.1.1.1', 'h x').replace('a..b', 'h&x'), token: TOKEN }), c.Refused, bad);
    }
    const strange = "a'b $(id) \"c\" \\ ;&|*";
    assert.strictEqual(spawnSync('bash', ['-c', `printf %s ${c.quote(strange)}`], { encoding: 'utf8' }).stdout, strange);
});

test('the enrolment token is in no command and in no message', () => {
    const { text: t, token } = c.command(CATALOGUE, NEW, { action: 'install', setup: 'worker', ...FORM });
    assert.ok(token && t.endsWith('node --auto --hub-host=10.0.0.2 --token-file=TOKEN_FILE'), t);
    assert.ok(!t.includes(TOKEN));
    const bad = `nte2.${'a'.repeat(43)}`;
    assert.throws(() => text(NEW, { action: 'install', setup: 'worker', coordinator: 'h', token: bad }), (e) => e instanceof c.Refused && !e.message.includes(bad));
});

test('a computer that lacks something hears it before anything starts', () => {
    const setup = (id) => CATALOGUE.setups.find((s) => s.id === id);
    const of = (id, computer, folder = null) => Object.fromEntries(c.fits(setup(id), { folder, computer: { ...COMPUTER, ...computer } }).map((r) => [r.what, r.fit]));
    assert.deepStrictEqual(of('box', { memory_gb: 15.5 }), { Memory: 'yes', 'Free disk space': 'yes', 'Processor cores': 'yes' }, 'sold as 16 GB');
    assert.strictEqual(of('box', { memory_gb: 7.6 }).Memory, 'tight');
    assert.strictEqual(of('box', { disk_gb: 9 })['Free disk space'], 'tight');
    assert.strictEqual(of('worker', { gpus: [] })['Graphics card'], 'no');
    assert.strictEqual(of('box', { programs: ['python3'] }).git, 'no');
    assert.strictEqual(of('box', { programs: ['python3'] }, '/there').git, undefined, 'the platform is here already');
});

test('what a computer answers is understood, also from an older version', () => {
    const seen = c.read('memory_kb=16000000\ncores=8\ndisk_kb=1048576\ngpu=NVIDIA A, 1 MiB\ngpu=NVIDIA B, 2 MiB\nhas=git\nfolder=/x=y\nenv=yes\nphase=0\nphase=1\nphase=2\nversion=v1\n');
    assert.deepStrictEqual([seen.state, seen.folder, seen.modules, seen.running, seen.computer.gpus.length, seen.computer.disk_gb], ['installed', '/x=y', null, 'unknown', 2, 1]);
    assert.strictEqual(c.read('folder=/x\nenv=yes\nphase=0\n').state, 'unfinished');
    assert.strictEqual(c.read('folder=/x\n').state, 'none');
    // Nothing yet that knows the modules and the address: they are chosen again.
    assert.strictEqual(c.read('folder=/x\nphase=0\nphase=1\n').state, 'none');
    const worker = c.read('folder=/x\nphase=2\n');
    assert.deepStrictEqual([worker.state, worker.worker], ['none', true]);
    const full = c.read('folder=/x\nenv=yes\nphase=2\noverview={"address":"h","state":"running","modules":[]}\n');
    assert.deepStrictEqual([full.running, full.address], ['running', 'h']);
    assert.strictEqual(c.read('window=zenity\nfolder=/x\n').window, false, 'its installer has no window yet');
    assert.strictEqual(c.read('window=zenity\n').window, true);
});

test('a choice is saved as a file and read again', () => {
    assert.deepStrictEqual(c.fromFile(c.asFile(['speech', 'models']), CATALOGUE), ['models', 'speech']);
    for (const bad of ['', '{}', '[]', '{"nettrades":"modules","version":2,"modules":["models"]}', c.asFile(['kubernetes']), c.asFile([]), c.asFile([{ a: 1 }])]) {
        assert.throws(() => c.fromFile(bad, CATALOGUE), c.Refused, bad);
    }
});

test('the WSL system: Ubuntu first, never the one of Docker Desktop', () => {
    assert.deepStrictEqual(c.systems('\uFEFFdocker-desktop\r\nDebian\r\nUbuntu-24.04\r\n'), ['Ubuntu-24.04', 'Debian']);
    assert.deepStrictEqual(c.systems('U\0b\0u\0n\0t\0u\0\r\0\n\0'), ['Ubuntu']);
    assert.deepStrictEqual(c.systems('Windows Subsystem for Linux has no installed distributions.\r\n/x\r\n').filter((n) => /[/]/.test(n)), []);
});

test('lines without colours, and only the end of one that is written over', () => {
    assert.strictEqual(c.clean('\u001b[0;32m[INFO]\u001b[0m ready'), '[INFO] ready');
    assert.strictEqual(c.clean(' 10%\r 55%\r100%'), '100%');
});

// ── Running, with a platform that only writes what it was asked ─────────────
const skip = process.platform !== 'linux' || spawnSync('sh', ['-c', 'command -v script']).status !== 0;

function platform(t, setup) {
    const home = fs.mkdtempSync(path.join(os.tmpdir(), 'nt-home-'));
    t.after(() => fs.rmSync(home, { recursive: true, force: true }));
    const root = path.join(home, 'nettrades-platform');
    fs.mkdirSync(path.join(root, 'scripts', 'lib'), { recursive: true });
    fs.mkdirSync(path.join(root, 'deploy', 'docker'), { recursive: true });
    fs.writeFileSync(path.join(root, 'scripts', 'nettrades-setup.sh'), `#!/bin/bash\n${setup}\n`, { mode: 0o755 });
    fs.writeFileSync(path.join(root, 'scripts', 'ask-password.sh'), '#!/bin/bash\n', { mode: 0o755 });
    fs.writeFileSync(path.join(root, 'deploy', 'docker', 'catalogue.json'), JSON.stringify(CATALOGUE, null, 2));
    // Programs that say yes, so that the answer isn't this computer's own.
    const bin = path.join(home, 'bin');
    fs.mkdirSync(bin);
    for (const [name, body] of Object.entries({ sudo: 'exit 0', docker: 'exit 1', 'nvidia-smi': 'echo "NVIDIA A, 24576 MiB"' })) {
        fs.writeFileSync(path.join(bin, name), `#!/bin/sh\n${body}\n`, { mode: 0o755 });
    }
    const events = [];
    const env = { ...process.env, HOME: home, PATH: `${bin}:${process.env.PATH}` };
    const deploy = c.createDeploy({
        platform: 'linux', home, root: null, shipped: () => CATALOGUE, send: (e) => events.push(e),
        spawn: (program, args, options) => spawn(program, args, { ...options, env }),
    });
    return { deploy, events, home, root };
}

test('it runs in a terminal of its own, shows the phases, and hands over the token in a private file', { skip }, async (t) => {
    const { deploy, events, home } = platform(t, `
[ -t 0 ] && [ -t 1 ] && echo "terminal, window \${NETTRADES_ASK_WINDOW}, \${COMPOSE_PROGRESS}"
echo " Phase 0 — System Preparation & Hardening"; echo " Phase 2 — Services"
for a in "$@"; do case $a in --token-file=*) f=\${a#*=}; stat -c 'rights %a' "$f"; cp "$f" ~/got; echo "$f" > ~/where ;; esac; done
exit 3`);
    const seen = await deploy.look();
    assert.deepStrictEqual([seen.host, seen.how, seen.folder], ['linux', 'here', path.join(home, 'nettrades-platform')]);
    const planned = deploy.plan(seen, { action: 'install', setup: 'worker', ...FORM });
    const r = await deploy.go({ action: 'install', setup: 'worker', ...FORM });
    assert.strictEqual(r.code, 3);
    const s = deploy.status();
    assert.ok(s.lines.includes('terminal, window 1, plain'), s.lines.join('\n'));
    assert.ok(s.lines.includes('rights 600'));
    assert.deepStrictEqual(s.phase, { number: 2, name: 'Services' });
    assert.strictEqual(fs.readFileSync(path.join(home, 'got'), 'utf8'), `${TOKEN}\n`);
    assert.ok(!fs.existsSync(fs.readFileSync(path.join(home, 'where'), 'utf8').trim()), 'the file is deleted');
    assert.ok(!JSON.stringify([s, events, planned]).includes(TOKEN));
    assert.strictEqual(s.text.replace(/--token-file=\S+/, '--token-file=TOKEN_FILE'), planned.text, 'what was shown is what ran');
    assert.deepStrictEqual(events.at(-1), { end: true });
});

test('cancelling reaches what the installer started, and it can be started again', { skip }, async (t) => {
    const { deploy, home } = platform(t, 'echo $$ > ~/pid; echo started; if [ -f ~/twice ]; then exit 0; fi; touch ~/twice; sleep 60; echo late');
    await deploy.look();
    const going = deploy.go({ action: 'install', setup: 'box' });
    while (!(deploy.status()?.lines || []).includes('started')) await new Promise((r) => setTimeout(r, 20));
    assert.match((await deploy.go({ action: 'install', setup: 'box' })).refused, /runs already/);
    assert.strictEqual(deploy.cancel(), true);
    const r = await going;
    assert.ok(r.cancelled && r.code !== 0);
    assert.ok(!deploy.status().lines.includes('late'));
    assert.throws(() => process.kill(Number(fs.readFileSync(path.join(home, 'pid'), 'utf8')), 0), 'the installer has ended');
    assert.strictEqual(deploy.cancel(), false);
    assert.strictEqual((await deploy.go({ action: 'install', setup: 'box' })).code, 0);
});

test('cancelling asks again when what was running took the first Ctrl+C for itself', { skip }, async (t) => {
    const { deploy } = platform(t, "trap 'trap - INT' INT; echo started; sleep 60; echo on; sleep 60; echo late");
    await deploy.look();
    const going = deploy.go({ action: 'install', setup: 'box' });
    while (!(deploy.status()?.lines || []).includes('started')) await new Promise((r) => setTimeout(r, 20));
    const from = Date.now();
    assert.strictEqual(deploy.cancel(), true);
    const r = await going;
    assert.ok(r.cancelled && r.code !== 0, JSON.stringify(r));
    assert.ok(Date.now() - from < 14_000, 'it ended by itself, before it would be stopped by force');
    assert.ok(deploy.status().lines.some((l) => l.endsWith('on')) && !deploy.status().lines.includes('late'));
});

test('a request that is refused gets an answer, and the next one runs', { skip }, async (t) => {
    const { deploy, home } = platform(t, 'touch ~/ran');
    for (const request of [{}, { action: 'x' }, { action: 'install' }, { action: 'install', setup: 'box', address: 'a b' }, { action: 'install', setup: 'worker', coordinator: 'h', token: 'x' }]) {
        assert.ok((await deploy.go(request)).refused, JSON.stringify(request));
        assert.strictEqual(deploy.status(), null);
    }
    assert.ok(!fs.existsSync(path.join(home, 'ran')));
    assert.strictEqual((await deploy.go({ action: 'install', setup: 'box' })).code, 0);
});

test('without a way to ask for the password it starts nothing and gives the command', { skip }, async (t) => {
    const { deploy, home } = platform(t, 'touch ~/ran');
    fs.writeFileSync(path.join(home, 'bin', 'sudo'), '#!/bin/sh\nexit 1\n', { mode: 0o755 });
    fs.rmSync(path.join(home, 'nettrades-platform', 'scripts', 'ask-password.sh'));
    const seen = await deploy.look();
    assert.strictEqual(seen.how, process.getuid() === 0 ? 'here' : 'copy');
    if (seen.how === 'here') return;
    assert.ok(deploy.plan(seen, { action: 'install', setup: 'box' }).text);
    assert.match((await deploy.go({ action: 'install', setup: 'box' })).refused, /terminal/);
    assert.ok(!fs.existsSync(path.join(home, 'ran')));
});

test('a backup is brought back by its name, and only from the usual folder', () => {
    const name = 'nettrades-backup-2026-12-26_02-00-00.tar.gz';
    assert.strictEqual(text(HAS, { action: 'restore', backup: name }).split(' && ').at(-1), `./scripts/restore.sh ~/.nettrades/backups/${name} --auto`);
    for (const bad of [undefined, '', '../x.tar.gz', `../${name}`, `/tmp/${name}`, `${name};id`, 'nettrades-backup-$(id).tar.gz', `${name}\n`, 'other.tar.gz', `${name}.gpg.sh`, [name]]) {
        assert.throws(() => text(HAS, { action: 'restore', backup: bad }), undefined, JSON.stringify(bad));
    }
    assert.ok(text(HAS, { action: 'restore', backup: `${name}.gpg` }).includes(`${name}.gpg --auto`));
    assert.throws(() => text(NEW, { action: 'restore', backup: name }));
    assert.match(read('scripts', 'restore.sh'), /--auto/);
});

test('a program of the platform runs in its folder, with the words exactly as they are', { skip }, async (t) => {
    const { deploy, root } = platform(t, 'exit 0');
    fs.writeFileSync(path.join(root, 'scripts', 'say'), '#!/bin/bash\npwd\nprintf "[%s]\\n" "$@"\necho wrong >&2\nexit 4\n', { mode: 0o755 });
    const r = await deploy.inside(['./scripts/say', 'a b', '$(id)', ';', '*', "it's"]);
    assert.deepStrictEqual(r, { code: 4, out: `${fs.realpathSync(root)}\n[a b]\n[$(id)]\n[;]\n[*]\n[it's]\n`, err: 'wrong\n' });
    // Also a script that has lost its mark as a program, as on some drives.
    fs.chmodSync(path.join(root, 'scripts', 'say'), 0o644);
    assert.deepStrictEqual(await deploy.inside(['./scripts/say', 'a']), { code: 4, out: `${fs.realpathSync(root)}\n[a]\n`, err: 'wrong\n' });
    fs.rmSync(root, { recursive: true });
    assert.notStrictEqual((await deploy.inside(['./scripts/say'])).code, 0);
});

test('without a Coordinator on this computer nothing is run', { skip }, async (t) => {
    const { deploy, root } = platform(t, 'exit 0');
    fs.rmSync(root, { recursive: true });
    assert.deepStrictEqual(await deploy.inside(['id']), { code: -1, out: '', err: 'There is no Coordinator on this computer.' });
});

test('a new password comes from the command of the platform, and is kept nowhere', { skip }, async (t) => {
    const { deploy, root } = platform(t, 'exit 0');
    const say = (script) => fs.writeFileSync(path.join(root, 'scripts', 'nettrades'), `#!/bin/bash\n${script}\n`, { mode: 0o755 });
    say('printf "%s\\n" "$@" > asked; echo "E-mail:    ada@example.org"; echo "Password:  a-First-1"; echo "You choose your own."');
    const asked = () => fs.readFileSync(path.join(root, 'asked'), 'utf8').trim().split('\n');
    const given = { success: true, email: 'ada@example.org', password: 'a-First-1' };
    assert.deepStrictEqual(await deploy.newPassword(), given);
    assert.deepStrictEqual(asked(), ['new-password', '--yes']);
    assert.deepStrictEqual(await deploy.newPassword({ email: " o'neil+$(id)@example.org ", secondFactor: true }), given);
    assert.deepStrictEqual(asked(), ['new-password', "o'neil+$(id)@example.org", '--second-factor', '--yes']);
    assert.ok(!JSON.stringify(deploy.status()).includes('a-First-1'));

    // Only a yes of the page takes the second factor away.
    await deploy.newPassword({ secondFactor: 'yes' });
    assert.deepStrictEqual(asked(), ['new-password', '--yes']);

    fs.rmSync(path.join(root, 'asked'));
    for (const email of ['--second-factor', '-a@b', 'a b@c', 'ada', 'a@b\n--yes', `${'a'.repeat(250)}@b.org`]) {
        assert.deepStrictEqual(await deploy.newPassword({ email }), { success: false, error: "That isn't an e-mail address." }, email);
    }
    assert.ok(!fs.existsSync(path.join(root, 'asked')), 'something was run');

    say('echo "There are several owners. Name one of them:" >&2; echo "  ada@example.org" >&2; exit 1');
    assert.deepStrictEqual(await deploy.newPassword({}), { success: false, error: 'There are several owners. Name one of them:\n  ada@example.org' });
    say('echo "Usage: nettrades {deploy|status} [options]"; exit 1');
    assert.match((await deploy.newPassword({})).error, /older version/);
    say('exit 1');
    assert.match((await deploy.newPassword({})).error, /Is it running/);
});

test('what it reads is what src/core/new_password.py writes', () => {
    const source = read('src', 'core', 'new_password.py');
    for (const line of ['print(f"E-mail:    {named}")', 'print(f"Password:  {password}")']) assert.ok(source.includes(line), line);
});

// ── Windows, with a stand-in for wsl.exe ────────────────────────────────────
function windows(answers) {
    const asked = [];
    const deploy = c.createDeploy({
        platform: 'win32', home: 'C:\\Users\\a', root: 'C:\\x', shipped: () => CATALOGUE, send() {},
        spawn: (program, args, options) => {
            asked.push([program, args, options]);
            const child = new EventEmitter();
            child.stdout = new EventEmitter(); child.stderr = new EventEmitter(); child.stdin = new EventEmitter();
            child.stdin.end = () => {}; child.kill = () => {};
            const [code, out] = answers(program, args);
            setImmediate(() => { child.stdout.emit('data', out); child.emit('close', code); });
            return child;
        },
    });
    return { deploy, asked };
}

test('on Windows it looks and runs in WSL, and says what is missing without it', async () => {
    assert.strictEqual((await windows(() => [1, '']).deploy.look()).missing, 'wsl');
    assert.strictEqual((await windows(() => [0, 'docker-desktop\r\n']).deploy.look()).missing, 'linux');
    const { deploy, asked } = windows((program, args) => (args[0] === '--list' ? [0, 'Ubuntu-24.04\r\n']
        : [0, 'memory_kb=33000000\ncores=8\ndisk_kb=900000000\nhas=git\nhas=python3\nhas=script\n']));
    const seen = await deploy.look();
    assert.deepStrictEqual([seen.host, seen.how, seen.state], ['windows', 'window', 'none']);
    assert.deepStrictEqual(asked[1][1].slice(0, 6), ['-d', 'Ubuntu-24.04', '--cd', '~', '--exec', 'sh']);
    assert.ok(!asked[1][1].includes('C:\\x'), 'a Windows folder means nothing there');
    assert.deepStrictEqual(await deploy.go({ action: 'install', setup: 'box' }), { window: true });
    const [program, args, options] = asked.at(-1);
    assert.deepStrictEqual([program, options.windowsVerbatimArguments, options.shell], ['cmd.exe', true, false]);
    assert.ok(args.at(-1).includes(deploy.plan(seen, { action: 'install', setup: 'box' }).text), args.at(-1));
});

test('elsewhere the tab says where a Coordinator can run', async () => {
    const deploy = c.createDeploy({ platform: 'darwin', home: '/', root: null, shipped: () => CATALOGUE, send() {}, spawn() { throw new Error('nothing is started'); } });
    const seen = await deploy.look();
    assert.deepStrictEqual([seen.host, seen.missing], ['other', 'linux']);
    assert.match(deploy.plan(seen, { action: 'install', setup: 'box' }).refused, /Linux/);
});

test('the Launcher runs no Compose and reads no .env for this, and ships the list', () => {
    const code = fs.readFileSync(path.join(__dirname, '..', 'deploy-control.js'), 'utf8').replace(/^\s*\/\/.*$/gm, '');
    assert.ok(!/compose (up|down)|readFile|shell: true/.test(code));
    const main = require('./page-source').mainSource();
    assert.ok(!/run-install|run-quick-setup|set-tenant-config|nettrades-setup\.sh', 'all'/.test(main));
    const { build } = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
    for (const f of ['deploy-control.js', 'deploy-view.js', 'deploy-view.css']) assert.ok(build.files.includes(f), f);
    // One by one: a folder here is searched by electron-builder from top to bottom, and on a
    // Coordinator deploy/docker holds folders of the services that only they can read.
    const taken = build.extraResources.filter((r) => r.from.startsWith('../deploy/'));
    assert.deepEqual(taken.map((r) => r.to), ['docker-compose.yaml', 'catalogue.json', '.env.example'].map((f) => `deploy/docker/${f}`));
    for (const r of taken) {
        assert.equal(r.from, `../${r.to}`);
        assert.ok(fs.statSync(path.join(__dirname, '..', r.from)).isFile(), r.from);
    }
});
