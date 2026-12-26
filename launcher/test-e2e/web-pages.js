// =============================================================================
// FILE: launcher/test-e2e/web-pages.js
// PURPOSE:
//   The Coordinator's web pages (deploy/docker/nettrades-ui): the chat, the
//   admin console and the sign-in page, in a real browser window. A small
//   server stands in for the app. It hands out the same files, with the
//   policy the app sends (app/headers.py), and gives answers and names that
//   contain HTML. The test checks that:
//     - the pages work under the policy, and ask nothing of another site;
//     - an answer appears as it is written, with its formatting;
//     - what comes from a model, a NODE or a person is shown as text;
//     - opening a tab of the console only reads, and a button does what it
//       says, or the page says why not;
//     - the operational mode is switched with one press when the new mode is
//       stricter, and only after a "yes" when it is looser;
//     - an administrator decides which model answers (the panel itself is
//       tested in model-rule.js).
//   The files here belong to the app, but the tools to open a page in a
//   browser on CI are the Launcher's.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:web-pages   (needs a display). test/screens.test.js
//   runs it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, visit, finish, ROOT } = require('./screen');
const { rulesCoordinator } = require('./rules-stand-in');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

const UI = path.join(ROOT, '..', 'deploy', 'docker', 'nettrades-ui');
const read = (...name) => fs.readFileSync(path.join(...name), 'utf8');

// Text that would do something if a page ever read it as HTML.
const EVIL = `<img src=x onerror="document.title='owned'"><script>document.title='owned'</script>`;

// ─── The stand-in for the app ────────────────────────────────────────────────

const [, policyText] = /^PAGE_POLICY = \(\n([\s\S]*?)\n\)/m.exec(read(UI, 'app', 'headers.py'));
const POLICY = [...policyText.matchAll(/"([^"]*)"/g)].map((m) => m[1]).join('');

/** Fills in a page as the app does: {% if name %} and {{ name }}. */
function page(name, values) {
    const escaped = (v) => String(v || '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
    return read(UI, 'templates', name)
        .replace(/\{% if (\w+) %\}([\s\S]*?)(?:\{% else %\}([\s\S]*?))?\{% endif %\}/g, (_, n, yes, no) => (values[n] ? yes : no || ''))
        .replace(/\{\{ (?:next or )?'?([\w/]+)'? \}\}/g, (_, n) => escaped(values[n]));
}

const asked = [];  // every request the server got: "GET /admin/api/nodes"
const bodies = {}; // the last body sent to an address
let questionCame;  // called when a question arrives, with the function that writes the answer
const question = new Promise((r) => { questionCame = r; });

// The files the image takes from the Launcher (markdown.js and others).
const SHARED = [...read(UI, 'Dockerfile').matchAll(/^COPY launcher\/(\S+) \.\/static\/$/gm)].map((m) => m[1]);

const MODE_NAMES = { sovereign: '100% Sovereign AI', hybrid: 'Hybrid Mode', cloud: 'Cloud' };
const mode = (value) => ({ mode: value, name: MODE_NAMES[value], changed_at: '2026-12-24T10:00:00Z', changed_by: 'service:x', changed_by_name: EVIL, connected: { marketplace: [], external: [EVIL] } });

const ENGINE = { state: 'off', why: '', places: null, context_tokens: null };
const cluster = (more) => ({ cluster: {
    id: 8, name: EVIL, model: `acme ${EVIL}`, running: false, engine: ENGINE, allow_dynamo_fallback: true, memory_mb: 23552,
    computers: [{ name: EVIL, online: true, in_use: false, memory_mb: 23552 }, { name: 'desk-2', online: false, in_use: false, memory_mb: 23552 }],
    layer_assignment: { 1: { hostname: EVIL, wg_ip: '10.0.0.2', rpc_port: 50052, start_layer: 0, end_layer: 20, share: 0.5 } },
    ...more,
} });
// The Coordinator behind /admin/api/coordinator/, which the app passes requests on to.
const rules = rulesCoordinator({ person: EVIL });

const LISTS = {
    '/admin/api/operational-mode': mode('sovereign'),
    '/api/models': [{ id: 'qwen3.5-9b', name: `Qwen ${EVIL}` }],
    '/api/health': { status: 'ok' },
    '/admin/api/backups': [{ name: `nettrades-backup-1 ${EVIL}`, path: "/backups/it's.tar.gz", size: 5 * 1024 * 1024, created: 1766600000 }],
    '/admin/api/backup/config': { repository: '/mnt/backup', schedule: '0 3 * * *' },
    '/admin/api/containers': { error: null, containers: [
        { name: `postgres ${EVIL}`, service: 'postgres', state: 'running', status: 'Up 2 hours', health: 'healthy' },
        { name: 'asr', service: 'asr', state: 'exited', status: 'Exited (1)', health: '' }] },
    '/admin/api/nodes': { nodes: [{ hostname: EVIL, role: 'worker', is_healthy: true, vram_total_mb: 16384, gpu_count: 0, last_heartbeat: '2026-12-24T10:00:00Z' }] },
    '/admin/api/cluster': cluster({}),
    '/admin/api/routing': { events: [{ ts: '2026-12-24T10:00:00Z', event: 'failover_tier2', track: 'dynamo', detail: EVIL }] },
};

const server = http.createServer((req, res) => {
    const { pathname } = new URL(req.url, 'http://x');
    asked.push(`${req.method} ${req.url}`);
    const send = (type, body, status = 200) => {
        res.writeHead(status, { 'Content-Type': type, 'Content-Security-Policy': POLICY, 'Cache-Control': 'no-store' });
        res.end(body);
    };
    const json = (d, status) => send('application/json', JSON.stringify(d), status);
    const passedOn = '/admin/api/coordinator';
    if (pathname.startsWith(`${passedOn}/`)) {
        let body = '';
        req.on('data', (d) => { body += d; });
        req.on('end', () => {
            const a = rules.answer(req.method, req.url.slice(passedOn.length), body && JSON.parse(body));
            json(a.data, a.status);
        });
        return;
    }
    if (req.method === 'POST' || req.method === 'PUT') {
        let body = '';
        req.on('data', (d) => { body += d; });
        req.on('end', () => {
            bodies[pathname] = body;
            if (req.method === 'PUT') {
                // Like the Coordinator: a change decided on another mode than the one in force is refused.
                const now = LISTS[pathname];
                const change = JSON.parse(body);
                if (change.previous_mode !== now.mode) return json({ detail: `Someone changed the mode in the meantime. It is now ${now.name}.` }, 409);
                LISTS[pathname] = mode(change.mode);
                return json(LISTS[pathname]);
            }
            const script = { '/admin/api/backup/run': 'backup.sh', '/admin/api/restore': 'restore.sh' }[pathname];
            if (pathname === '/api/chat') {
                res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Content-Security-Policy': POLICY });
                questionCame((text) => (text === undefined ? res.end('data: [DONE]\n\n')
                    : res.write(`data: ${JSON.stringify({ choices: [{ delta: { content: text } }] })}\n\n`)));
            } else if (script) {
                // One line arrives in two halves, as it can over a network.
                res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Content-Security-Policy': POLICY });
                res.write('data: [INFO] Exec');
                setTimeout(() => res.end(`uting: ${script}\n\ndata: ${EVIL}\n\ndata: [DONE] exit=0\n\n`), 50);
            } else if (pathname === '/admin/api/backup/config') json({ detail: 'The schedule is not a cron expression' }, 400);
            else if (pathname in LISTS) json(LISTS[pathname]);
            else json({ success: true, ok: true, message: 'Reachable' });
            return undefined;
        });
        return;
    }
    if (pathname in LISTS) return json(LISTS[pathname]);
    if (pathname === '/') return send('text/html', page('index.html', { version: '9.9', user_name: `Ada ${EVIL}`, is_admin: 'yes' }));
    if (pathname === '/admin') return send('text/html', page('admin.html', { user_name: `ada ${EVIL}`, asr_service_url: 'http://asr:9000' }));
    if (pathname === '/admin/login') return send('text/html', page('login.html', { error: EVIL }));
    const name = path.basename(pathname);
    const file = SHARED.includes(name) ? path.join(ROOT, name) : path.join(UI, 'static', name);
    if (!pathname.startsWith('/static/') || !fs.existsSync(file)) return send('text/plain', 'not found', 404);
    return send(name.endsWith('.css') ? 'text/css' : 'text/javascript', fs.readFileSync(file));
});

// ─── The checks ──────────────────────────────────────────────────────────────

app.whenReady().then(async () => {
    await new Promise((r) => server.listen(0, '127.0.0.1', r));
    const base = `http://127.0.0.1:${server.address().port}`;
    const checks = {};
    const elsewhere = [];
    const violations = [];
    const prepare = (win) => win.webContents.session.webRequest.onBeforeRequest((d, go) => {
        if (!d.url.startsWith(`${base}/`) && !/^(data|blob|devtools):/.test(d.url)) elsewhere.push(d.url);
        go({});
    });
    // Whether a page holds something that text was turned into.
    const harmless = "document.title !== 'owned' && !document.querySelector('main img, main script, aside img, .login-container img')";

    // The chat.
    let p = await visit(`${base}/`, { prepare });
    const box = "document.getElementById('message-input')";
    await p.until('the models', "document.getElementById('model-select').options.length === 2");
    checks.whoIsSignedIn = await p.js("document.querySelector('.user-name').textContent.startsWith('Ada <img') && [...document.querySelectorAll('.user-menu-dropdown a')].map((a) => a.textContent).join() === 'Admin console,Log out'");
    checks.version = await p.js("document.getElementById('version-text').textContent === 'v9.9'");
    await p.js("document.querySelector('.chip').click(); 0;");
    checks.suggestionFillsTheBox = await p.js(`${box}.value === 'Summarise the current GPU cluster status'`);
    await p.js(`${box}.value = ${JSON.stringify(`What is ${EVIL}?`)}; ${box}.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true })); 0;`);
    await p.until('the dots while it waits', "document.querySelector('.message.assistant .typing')");
    const writeAnswer = await question; // no text ends the answer
    writeAnswer('The **first** words');
    await p.until('the first words, before the answer has ended', "document.querySelector('.message.assistant strong')?.textContent === 'first'");
    writeAnswer(` ${EVIL}\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n[a link](javascript:document.title='owned') ![a picture](http://pictures.example/x.png)`);
    writeAnswer();
    await p.until('the end of the answer', "/ ms$/.test(document.querySelector('.message.assistant .message-meta')?.textContent)");
    checks.answerIsText = await p.js(`${harmless} && document.querySelector('.message.assistant .content').textContent.includes(${JSON.stringify(EVIL)})`);
    checks.answerIsFormatted = await p.js("document.querySelectorAll('.message.assistant td').length === 2");
    checks.onlyWebLinks = await p.js("[...document.querySelectorAll('.message.assistant a')].map((a) => a.href).join() === 'http://pictures.example/x.png'");
    checks.questionIsText = await p.js(`document.querySelector('.message.user .content').textContent === ${JSON.stringify(`What is ${EVIL}?`)}`);
    checks.conversationIsListed = await p.js("document.querySelector('.conv-item.active').textContent.startsWith('What is <img')");
    await p.js("document.getElementById('new-chat').click(); 0;");
    checks.newChatIsEmpty = await p.js("!document.querySelector('.message') && !!document.querySelector('#chat-scroll .empty-state') && document.querySelectorAll('.conv-item').length === 2");
    await p.js("document.querySelectorAll('.conv-item')[1].click(); 0;");
    checks.earlierChatOpens = await p.js("document.querySelectorAll('.message').length === 2");
    const saved = new Promise((r) => p.win.webContents.session.once('will-download', (event, item) => { r(item.getFilename()); event.preventDefault(); }));
    await p.click("document.getElementById('export-chat')");
    checks.chatCanBeSaved = /^nettrades-chat-\d+\.md$/.test(await saved);
    await p.js("document.getElementById('theme-toggle').click(); 0;");
    const theme = await p.js('document.documentElement.dataset.theme');
    violations.push(...p.violations);
    p.win.destroy();

    // The admin console: it opens on the operational mode.
    asked.length = 0;
    p = await visit(`${base}/admin`);
    const inForce = (value) => `document.querySelector('#tab-mode.active [data-mode=${value}][aria-pressed=true]') && document.querySelectorAll('#tab-mode [aria-pressed=true]').length === 1`;
    const asksFirst = "document.querySelector('.mode-switch-question').hidden === false";
    const said = "document.querySelector('.mode-switch-status').textContent";
    const puts = () => asked.filter((a) => a.startsWith('PUT '));
    const choose = (value) => p.js(`document.querySelector('[data-mode=${value}]').click(); 0;`);
    await p.until('the mode in force', inForce('sovereign'));
    checks.onlyTheOpenTabIsLoaded = asked.filter((a) => a.includes('/admin/api/')).join() === 'GET /admin/api/operational-mode';
    checks.whoChoseTheMode = await p.js("document.querySelector('.mode-switch-detail').textContent.startsWith('Chosen by <img')");
    await choose('sovereign');
    checks.theModeInForceDoesNothing = await p.js(`!(${asksFirst}) && ${said} === ''`);
    await choose('cloud');
    checks.aLooserModeAsks = await p.js(`${asksFirst} && document.querySelector('.mode-switch-question').textContent.includes('Connected now: <img') && document.activeElement.textContent === 'Keep 100% Sovereign AI'`);
    await p.js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); 0;");
    checks.escapeKeepsTheMode = await p.js(`!(${asksFirst}) && !!(${inForce('sovereign')}) && document.activeElement.dataset.mode === 'cloud'`);
    await choose('hybrid');
    await p.js("document.querySelector('.mode-switch-answers .btn-secondary').click(); 0;");
    checks.noKeepsTheMode = await p.js(`!(${asksFirst}) && !!(${inForce('sovereign')})`) && puts().length === 0;
    await choose('hybrid');
    await p.js("document.querySelector('.mode-switch-answers .btn-primary').click(); 0;");
    await p.until('the new mode', `${inForce('hybrid')} && ${said}.startsWith('Switched to 🟡 Hybrid Mode.')`);
    checks.aChangeNamesBothModes = puts().length === 1 && bodies['/admin/api/operational-mode'] === '{"mode":"hybrid","previous_mode":"sovereign"}';
    LISTS['/admin/api/operational-mode'] = mode('cloud'); // someone else, while this page was open
    await choose('sovereign');
    await p.until('that someone else changed it', `${inForce('cloud')} && ${said} === 'Not switched: Someone changed the mode in the meantime. It is now Cloud.'`);
    await choose('sovereign');
    await p.until('the stricter mode, without a question', inForce('sovereign'));
    checks.aStricterModeIsOnePress = puts().length === 3;
    checks.modeIsText = await p.js(harmless);

    // Which model answers.
    const models = "document.querySelector('#tab-models.active .model-rule')";
    await p.js("document.querySelector('[data-tab=models]').click(); 0;");
    await p.until('the rule in force', `${models}?.querySelector('.model-rule-now')?.textContent.startsWith('Now: people choose freely.')`);
    checks.openingTheModelsOnlyReads = rules.changesAsked().length === 0;
    checks.nothingToSaveLooksLikeIt = await p.js(`getComputedStyle(${models}.querySelector('[data-key=save]')).opacity === '0.5'`);
    await p.js(`${models}.querySelector('[data-choice=fixed] input').click(); 0;`);
    await p.js(`(() => { const s = ${models}.querySelector('[data-key=model]'); s.value = 'acme-assistant@v3'; s.dispatchEvent(new Event('change')); })(); 0;`);
    await p.js(`${models}.querySelector('[data-key=save]').click(); 0;`);
    await p.until('the new rule', `${models}.querySelector('.model-rule-now').textContent.startsWith('Now: always acme-assistant@v3. Set by <img')`);
    checks.oneModelForEverything = rules.changesAsked().join() === 'PUT /model-rules/organisation?version=0';
    checks.ruleIsText = await p.js(harmless);

    // Every tab, then the buttons.
    asked.length = 0;
    await p.js("document.querySelector('[data-tab=backup]').click(); 0;");
    await p.until('the backups', "document.querySelector('.backup-item')");
    checks.themeIsKept = await p.js('document.documentElement.dataset.theme') === theme;
    checks.adminName = await p.js("document.querySelector('.header strong').textContent.startsWith('ada <img')");
    const shows = {
        containers: "document.querySelectorAll('.container-row').length === 2 && document.querySelector('.container-row strong').textContent.startsWith('postgres <img')",
        nodes: "document.querySelector('#nodes-list td strong')?.textContent.startsWith('<img') && document.querySelectorAll('#nodes-list td')[4].textContent === '0'",
        cluster: "document.querySelector('#cluster-list h3')?.textContent.includes('<img') && [...document.querySelectorAll('#cluster-list td')].at(-1).textContent === '50.0%'",
        routing: "document.querySelector('.track-dynamo') && document.querySelectorAll('#routing-list tr').length === 9",
        studio: "/not configured/.test(document.getElementById('tab-studio').textContent)",
        voice: "document.getElementById('asr-url').value === 'http://asr:9000'",
        settings: "document.getElementById('tab-settings').offsetHeight > 0",
        mode: "document.querySelectorAll('.mode-switch-button').length === 3",
        models: "document.querySelectorAll('.model-rule-card').length === 4",
        backup: "document.getElementById('repo-url').value === '/mnt/backup'",
    };
    for (const [tab, there] of Object.entries(shows)) {
        await p.js(`document.querySelector('[data-tab=${tab}]').click(); 0;`);
        await p.until(`the ${tab} tab`, `document.querySelector('#tab-${tab}.active') && ${there}`);
    }
    checks.listsAreText = await p.js(harmless);
    checks.openingATabOnlyReads = asked.every((a) => a.startsWith('GET '));

    const press = (what) => p.js(`${what}.click(); 0;`);
    const log = "document.getElementById('log-terminal').textContent";
    const posts = () => asked.filter((a) => a.startsWith('POST '));
    await press("document.querySelector('[data-tab=containers]')");
    await p.until('the containers', shows.containers);
    await press("document.querySelector('.container-row .btn')"); // "Are you sure?": no
    checks.nothingWithoutAYes = posts().length === 0;
    await p.js('window.confirm = () => true; 0;');
    await press("document.querySelector('.container-row .btn')");
    await p.until('the containers again', shows.containers);
    checks.stopsTheRightOne = posts().join() === 'POST /admin/api/containers/stop/postgres';

    // The RPC cluster: started by its own id, and watched while it loads.
    const list = "document.getElementById('cluster-list').textContent";
    const seen = (id) => `document.getElementById('${id}').getClientRects().length > 0`;
    asked.length = 0;
    await press("document.querySelector('[data-tab=cluster]')");
    await p.until('the cluster', `${list}.includes('Offline') && ${seen('cluster-start')}`);
    checks.oneThatIsOffCanOnlyStart = !(await p.js(seen('cluster-stop')));
    LISTS['/admin/api/cluster'] = cluster({ running: true, engine: { ...ENGINE, state: 'starting' } });
    await press("document.getElementById('cluster-start')");
    await p.until('that it loads', `${list}.includes('Loading the model') && ${seen('cluster-stop')}`);
    checks.startsTheRightCluster = posts().join() === 'POST /admin/api/cluster/8/start';
    LISTS['/admin/api/cluster'] = cluster({ running: true, engine: { ...ENGINE, state: 'ready', places: 4, context_tokens: 4096 } });
    await p.until('that it is ready, by itself', `${list}.includes('Ready') && ${list}.includes('4 answers at once')`);
    await p.js('window.confirm = () => false; 0;');
    await press("document.getElementById('cluster-stop')");
    checks.asksBeforeAnswersAreLost = posts().length === 1;
    await p.js('window.confirm = () => true; 0;');
    LISTS['/admin/api/cluster/8/start'] = { error: `Too little memory ${EVIL}` };
    await press("document.getElementById('cluster-start')");
    await p.until('why it was not started', `${list}.startsWith('The cluster was not started: Too little memory <img')`);
    checks.clusterIsText = await p.js(harmless);

    await press("document.querySelector('[data-tab=backup]')");
    await press("document.querySelector('[data-do=backup]')");
    await p.until('the end of the backup', `${log}.includes('[DONE] exit=0')`);
    checks.logIsWholeAndText = await p.js(`${harmless} && ${log} === ${JSON.stringify(`[INFO] Executing: backup.sh\n${EVIL}\n[DONE] exit=0\n`)}`);
    await press("document.querySelector('[data-do=save-repository]')");
    await p.until('why it was not saved', `${log}.includes('[ERROR] The schedule is not a cron expression')`);
    await press("document.querySelector('.backup-item .btn')");
    await p.until('the end of the restore', `${log}.includes('restore.sh') && ${log}.includes('[DONE] exit=0')`);
    checks.restoresThatBackup = JSON.parse(bodies['/admin/api/restore']).backup_path === "/backups/it's.tar.gz";
    LISTS['/admin/api/nodes'] = { nodes: [], error: 'LangGraph HTTP 500' };
    await press("document.querySelector('[data-tab=nodes]')");
    await p.until('why there is no list', "document.querySelector('#nodes-list .failed')?.textContent === 'LangGraph HTTP 500'");
    violations.push(...p.violations);
    p.win.destroy();

    // The sign-in page.
    p = await visit(`${base}/admin/login`);
    checks.signIn = await p.js(`${harmless} && !!document.querySelector('form[action="/admin/login"] input[type=password]') && document.querySelector('.error-message').textContent.includes('<img')`);
    checks.signInHasItsStyle = await p.js("getComputedStyle(document.body).backgroundColor === 'rgb(13, 17, 23)'");
    violations.push(...p.violations);
    checks.pagesFollowThePolicy = violations.length === 0;
    checks.nothingFromElsewhere = elsewhere.length === 0;

    // The policy itself: this browser refuses to read text as HTML.
    checks.htmlIsRefused = await p.js("(() => { try { document.body.innerHTML = '<b>x</b>'; return false; } catch (e) { return e instanceof TypeError; } })()");
    finish(checks, { violations, elsewhere });
});
