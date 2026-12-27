// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/admin.js
// PURPOSE:
//   The admin console (templates/admin.html): the tabs, the lists on them,
//   and what each button does. The lists hold what other computers and the
//   log say, such as the name of a NODE, so every value is set as text
//   (dom.js). When something fails, the page says what.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, nodeTokens, ConnectionsAdmin, ConversationsAccess, ConversationsAdmin, ExpertsAdmin, FairnessAdmin, FirstPage, KeysAdmin, MailAdmin, ModeSwitch, ModelRule, NodesAdmin, PeopleAdmin, SettingsList, UpdatesAdmin, UsageView, WorkspacesAdmin */
'use strict';

const byId = (id) => document.getElementById(id);

// -----------------------------------------------------------------------------
// Asking the app
// -----------------------------------------------------------------------------

/** Sends a request, a POST when there is a body, and refuses a failure. */
async function request(path, body, method = 'POST') {
    const r = await fetch(path, body === undefined ? {} : {
        method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    if (r.ok) return r;
    const { detail } = await r.json().catch(() => ({}));
    throw new Error(typeof detail === 'string' ? detail : `HTTP ${r.status}`);
}

/** The answer as data. Some answers carry their error inside. */
async function ask(path, body) {
    const d = await (await request(path, body)).json();
    if (d.error) throw new Error(d.error);
    return d;
}

// -----------------------------------------------------------------------------
// The operational mode: the same panel as in the Launcher (mode-switch.js)
// -----------------------------------------------------------------------------
const MODE = '/admin/api/operational-mode';
const modePanel = ModeSwitch.panel({
    read: async () => {
        try { return ModeSwitch.fromCoordinator({ success: true, data: await ask(MODE) }); } catch (e) {
            return ModeSwitch.fromCoordinator({ success: false, error: e.message });
        }
    },
    change: async (_send, view, mode) => {
        await request(MODE, { mode, previous_mode: view.mode }, 'PUT');
        return { success: true };
    },
});
byId('tab-mode').append(modePanel);

// -----------------------------------------------------------------------------
// Which model answers: the same panel as in the Launcher (model-rule.js)
// -----------------------------------------------------------------------------

/** One request to the Coordinator, which the app passes on (PASSED_ON in admin.py). */
async function askCoordinator(method, path, body) {
    let r;
    try {
        r = await fetch(`/admin/api/coordinator${path}`, {
            method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body),
        });
    } catch {
        return { ok: false, error: "The Coordinator's web pages can't be reached. Is this computer still connected?" };
    }
    return { ok: r.ok, status: r.status, data: await r.json().catch(() => null) };
}
const modelPanel = ModelRule.panel({ call: askCoordinator });
const ratingsList = h('section', { class: 'card' });
byId('tab-models').append(modelPanel, ratingsList);

/** How often people said that a model's answer helped. Few people press the buttons, so the number of ratings is there too. */
async function loadRatings() {
    const why = { wrong: 'wrong', outdated: 'out of date', incomplete: 'incomplete', unclear: 'hard to understand', refused: 'no answer', other: 'something else' };
    const r = await askCoordinator('GET', '/ratings/models?days=30');
    const rows = r.ok ? r.data.models : [];
    ratingsList.replaceChildren(h('h3', {}, '👍 Did the answers help?'),
        h('p', {}, 'What people said about the answers of each model in the last 30 days. Few people say it, and rather those who are unhappy, so compare models with many ratings only.'),
        !r.ok ? h('p', { class: 'failed' }, `This can't be shown: ${r.data?.detail || r.error || `HTTP ${r.status}`}`)
            : !rows.length ? h('p', {}, 'Nobody has rated an answer yet.')
                : h('table', { class: 'data-table' }, h('thead', {}, h('tr', {}, ['Model', 'Ratings', 'Helped', 'Why not'].map((t) => h('th', {}, t)))),
                    h('tbody', {}, rows.map((m) => h('tr', {}, h('td', {}, m.model), h('td', {}, String(m.rated)),
                        h('td', {}, `${Math.round(100 * m.helpful / m.rated)}%`),
                        h('td', {}, Object.entries(m.reasons).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${why[k] || k}: ${n}`).join(', ') || '–'))))));
}
const settingsPanel = SettingsList.panel({ call: askCoordinator });
const firstPagePanel = FirstPage.panel({ call: askCoordinator });
byId('tab-settings').append(firstPagePanel, settingsPanel);
const peoplePanel = PeopleAdmin.panel({ call: askCoordinator });
const workspacesPanel = WorkspacesAdmin.panel({ call: askCoordinator });
byId('tab-people').append(peoplePanel, workspacesPanel);
const keysPanel = KeysAdmin.panel({ call: askCoordinator });
byId('tab-keys').append(keysPanel);
const fairnessPanel = FairnessAdmin.panel({ call: askCoordinator });
byId('tab-fairness').append(fairnessPanel);
const connectionsPanel = ConnectionsAdmin.panel({ call: askCoordinator });
const mailPanel = MailAdmin.panel({ call: askCoordinator });
byId('tab-connections').append(connectionsPanel, mailPanel);
const usagePanel = UsageView.panel({ call: askCoordinator });
byId('tab-usage').append(usagePanel);
const conversationsPanel = ConversationsAdmin.panel({ call: askCoordinator });
const accessPanel = ConversationsAccess.panel({ call: askCoordinator });
byId('tab-conversations').append(conversationsPanel, accessPanel);
// On the page that opens first, as long as nobody has chosen.
if (document.querySelector('[data-tab=conversations]')) {
    ConversationsAdmin.reminder({ call: askCoordinator, open: () => switchTab('conversations') }).then((el) => el && byId('tab-mode').prepend(el));
}
const updatesPanel = UpdatesAdmin.panel({ call: askCoordinator });
byId('tab-updates').append(updatesPanel);
const tokensPanel = nodeTokens(askCoordinator);
const nodesPanel = NodesAdmin.panel({ call: askCoordinator, known: async () => (await fetch('/static/model-catalog.json')).json() });
byId('tab-nodes').append(tokensPanel, nodesPanel);
const expertsPanel = ExpertsAdmin.panel({ call: askCoordinator });
byId('tab-experts').append(expertsPanel);

// -----------------------------------------------------------------------------
// The lists
// -----------------------------------------------------------------------------
const note = (text, kind = 'hint') => h('p', { class: kind }, text);
const pill = (good, text) => h('span', { class: `pill ${good ? 'running' : 'exited'}` }, text);

/** A table; a cell is a text or an element, and mono names the columns of addresses and times. */
function table(head, rows, mono = []) {
    return h('table', { class: 'data-table' },
        h('tr', {}, head.map((name) => h('th', {}, name))),
        rows.map((cells) => h('tr', {}, cells.map((cell, i) => h('td', { class: mono.includes(i) ? 'mono' : null }, cell)))));
}

/** Fills a list with what build() returns, or says why it can't. Quietly: what was there stays until then. */
async function fill(id, build, quiet = false) {
    if (!quiet) byId(id).replaceChildren(note('Loading…'));
    try {
        const content = await build();
        byId(id).replaceChildren(...[content].flat());
    } catch (e) {
        byId(id).replaceChildren(note(e.message, 'failed'));
    }
}

const loadContainers = () => fill('containers-list', async () => {
    const { containers } = await ask('/admin/api/containers');
    if (!containers.length) return note('No containers found.');
    return containers.map((c) => {
        const running = c.state === 'running';
        const action = (what, label, look) => h('button', { class: `btn btn-small ${look}`, click: () => containerAction(what, c.service) }, label);
        return h('div', { class: 'container-row' },
            h('div', {}, h('strong', {}, c.name), h('span', { class: 'hint' }, ` · ${c.service}`), h('div', { class: 'hint' }, c.status)),
            h('div', { class: 'row' },
                pill(running, c.state + (c.health ? ` · ${c.health}` : '')),
                running ? action('stop', '⏹ Stop', 'btn-secondary') : action('start', '▶️ Start', 'btn-primary'),
                action('restart', '🔄 Restart', 'btn-secondary')));
    });
});

async function containerAction(action, service) {
    if (!confirm(`Are you sure you want to ${action} ${service}?`)) return;
    byId('containers-list').replaceChildren(note(`Performing ${action} on ${service}…`));
    try {
        await ask(`/admin/api/containers/${action}/${encodeURIComponent(service)}`, {});
    } catch (e) {
        appendLog(`[ERROR] ${action} ${service}: ${e.message}`);
    }
    setTimeout(loadContainers, 1500);
}

const loadNodes = () => fill('nodes-list', async () => {
    const { nodes = [] } = await ask('/admin/api/nodes');
    if (!nodes.length) return note('No nodes registered.');
    return table(['Node', 'Role', 'Status', 'VRAM', 'GPUs', 'Last Heartbeat'], nodes.map((n) => [
        h('strong', {}, n.hostname),
        n.role,
        pill(n.is_healthy, n.is_healthy ? 'Healthy' : 'Unhealthy'),
        n.vram_total_mb ? `${(n.vram_total_mb / 1024).toFixed(0)} GB` : '—',
        n.gpu_count || 0,
        n.last_heartbeat ? new Date(n.last_heartbeat).toLocaleTimeString() : '—',
    ]), [5]);
});

// What has become of the cluster's engine (src/core/rpc_scheduler.py).
const CLUSTER_STATES = {
    off: 'Off',
    waiting: 'Waiting for its computers',
    starting: 'Loading the model',
    ready: 'Ready',
    failed: 'Not running, it is tried again by itself',
};
let shownCluster = null; // the cluster on the page, for the buttons
let refused = ''; // why the last start or stop was refused
let lookAgain; // the timer of this tab

async function loadCluster(quiet = false) {
    clearTimeout(lookAgain);
    if (!quiet) refused = '';
    await fill('cluster-list', async () => {
        shownCluster = (await ask('/admin/api/cluster')).cluster;
        const running = Boolean(shownCluster && shownCluster.running);
        byId('cluster-start').hidden = !shownCluster;
        byId('cluster-start').textContent = running ? '🔄 Start again' : '▶️ Start';
        byId('cluster-stop').hidden = !running;
        return shownCluster ? [refused && note(refused, 'failed'), aboutCluster(shownCluster)].flat().filter(Boolean) : note('No cluster yet. One is created with the API of the Coordinator (/rpc-clusters).');
    }, quiet);
    // It changes by itself: it loads its model, and computers come and go.
    if (shownCluster && shownCluster.running && byId('tab-cluster').classList.contains('active')) {
        lookAgain = setTimeout(() => loadCluster(true), 3000);
    }
}

function aboutCluster(c) {
    const gb = (mb) => `${(mb / 1024).toFixed(1)} GB`;
    const layers = Object.values(c.layer_assignment || {});
    const doing = (pc) => (pc.in_use ? 'In use' : c.running ? 'Joins at the next start' : 'Online');
    const { state, why, places, context_tokens: longest } = c.engine;
    return [
        h('h3', {}, c.name),
        h('p', {},
            pill(state === 'ready', CLUSTER_STATES[state] || state), ` ${c.model || 'No model chosen yet'}`,
            places && h('span', { class: 'hint' }, ` · ${places} answers at once, conversations of up to ${longest.toLocaleString()} tokens`)),
        why && note(why, 'failed'),
        h('h4', {}, `Computers (${gb(c.memory_mb)} online)`),
        c.computers.length ? table(['Computer', 'Status', 'Memory'], c.computers.map((pc) => [
            pc.name, pill(pc.online, pc.online ? doing(pc) : 'Offline'), gb(pc.memory_mb),
        ])) : note('None yet.'),
        layers.length && h('h4', {}, 'Layers of the model at the last start'),
        layers.length && table(['Computer', 'Address', 'Layers', 'Share'], layers.map((v) => [
            v.hostname, `${v.wg_ip}:${v.rpc_port}`, v.end_layer < v.start_layer ? 'none' : `${v.start_layer} → ${v.end_layer}`, `${(v.share * 100).toFixed(1)}%`,
        ]), [1]),
    ];
}

async function switchCluster(action) {
    const { id, running } = shownCluster;
    const lost = 'Answers that are being written now are lost.';
    const question = action === 'start' ? `Start the cluster again, with every computer that is online now? ${lost}` : `Stop the cluster? ${lost}`;
    if (running && !confirm(question)) return;
    refused = '';
    try { await ask(`/admin/api/cluster/${id}/${action}`, {}); } catch (e) {
        refused = `The cluster was not ${action === 'start' ? 'started' : 'stopped'}: ${e.message}`;
    }
    await loadCluster(true);
}

const loadRouting = () => fill('routing-list', async () => {
    const [{ events = [] }, { cluster }] = await Promise.all([ask('/admin/api/routing'), ask('/admin/api/cluster')]);
    const newest = events.slice().reverse();
    const last = newest[0];
    const c = cluster || {};
    const tier = (n, name, on, about) => [n, name, pill(on, on ? '✅ Enabled' : '❌ Disabled'), about];
    return [
        h('div', { class: 'card active-track' },
            h('h3', {}, 'Active Inference Track'),
            h('div', { class: `track track-${last && /^[a-z]+$/.test(last.track) ? last.track : 'none'}` }, last ? last.track : 'None'),
            h('div', { class: 'hint' }, last ? last.detail : 'No requests processed yet.')),
        h('div', { class: 'card' },
            h('h3', {}, 'Failover Policy'),
            table(['Tier', 'Name', 'Status', 'Notes'], [
                tier(1, 'Warm Spare', true, 'Automatic when a spare is available'),
                tier(2, 'Dynamo Fallback', c.allow_dynamo_fallback, 'Route to the data-centre tier (vLLM on V100 / Blackwell)'),
                tier(3, 'Partial RPC', c.allow_rpc_partial_fallback, 'Rebuild with fewer workers'),
                tier(4, 'GPU Marketplace', c.allow_marketplace_fallback, 'Rent same-model compute'),
                tier(5, 'External API', c.allow_external_api_fallback, 'OpenAI / Anthropic — leaves the network'),
                tier(6, 'Fail Loud (HTTP 503)', true, 'Always on. Never silently downgrades.'),
            ])),
        h('h3', {}, 'Recent Routing Events'),
        newest.length ? table(['Time', 'Event', 'Track', 'Detail'], newest.map((e) => [
            new Date(e.ts).toLocaleTimeString(),
            h('strong', { class: String(e.event).includes('fail') ? 'failed' : 'done' }, e.event),
            e.track || '—',
            h('span', { class: 'hint' }, e.detail),
        ]), [0]) : note('No events recorded.'),
    ];
});

// -----------------------------------------------------------------------------
// Background jobs (#273)
// -----------------------------------------------------------------------------
let jobNote = ''; // why the last change was refused

/** Seconds in the largest unit that fits: "1 day", "10 minutes". */
function duration(seconds) {
    const [size, name] = [[86400, 'day'], [3600, 'hour'], [60, 'minute'], [1, 'second']].find(([n]) => seconds % n === 0);
    return `${seconds / size} ${name}${seconds === size ? '' : 's'}`;
}

/** Changes or starts a job, and shows the list again with what the Coordinator said. */
async function onJob(method, path, body) {
    const r = await askCoordinator(method, path, body);
    const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
    jobNote = r.ok ? '' : `Not done: ${said}`;
    await loadJobs();
}

/** The choices for the time between two runs. The one in use is always among them. */
function howOften(job) {
    const times = [...new Set([600, 3600, 6 * 3600, 86400, 7 * 86400, job.every_seconds, job.default_every_seconds])].sort((a, b) => a - b);
    const change = (e) => {
        const every = Number(e.target.value);
        return onJob('PUT', `/jobs/${job.name}`, { enabled: job.enabled, every_seconds: every === job.default_every_seconds ? null : every });
    };
    return h('select', { change, 'aria-label': `How often ${job.name} runs` },
        times.map((t) => h('option', { value: t, selected: t === job.every_seconds }, `every ${duration(t)}${t === job.default_every_seconds ? ' (default)' : ''}`)));
}

const loadJobs = () => fill('jobs-list', async () => {
    const r = await askCoordinator('GET', '/jobs');
    if (!r.ok) throw new Error(r.error || `HTTP ${r.status}`);
    const time = (t) => (t ? new Date(t).toLocaleString() : '—');
    const state = (job) => (job.last_state
        ? [pill(job.last_state !== 'failed', job.last_state), h('div', { class: 'hint' }, time(job.last_finished_at || job.last_started_at), job.last_error && ` ${job.last_error}`)]
        : 'not yet');
    return [
        jobNote && note(jobNote, 'failed'),
        table(['Job', 'How often', 'Last run', 'Next run', ''], r.data.map((job) => [
            [h('strong', {}, job.about || job.name), h('div', { class: 'hint' }, job.name)],
            job.every_seconds ? howOften(job) : 'when it is needed',
            state(job),
            job.every_seconds ? (job.enabled ? time(job.next_run_at) : 'switched off') : '—',
            job.every_seconds && h('div', { class: 'row' },
                h('button', { class: 'btn btn-secondary', click: () => onJob('POST', `/jobs/${job.name}/run`) }, 'Run now'),
                h('button', { class: 'btn btn-secondary', click: () => onJob('PUT', `/jobs/${job.name}`, { enabled: !job.enabled, every_seconds: job.every_seconds === job.default_every_seconds ? null : job.every_seconds }) }, job.enabled ? 'Switch off' : 'Switch on')),
        ])),
    ];
});

// -----------------------------------------------------------------------------
// Changes: what was changed, by whom and when (#275)
// -----------------------------------------------------------------------------
const PARTS = {
    application_key: 'API keys', audit: 'The record itself', connection: 'Connections', conversation: 'Conversations', fairness: 'Fairness', file: 'Files', first_page: 'First page', inference_provider: 'Inference providers', job: 'Background jobs', key_files: 'Key files', review: 'Questions to experts', setting: 'Settings',
    model_rule: 'Models', node: 'Nodes', node_policy: 'Rules for nodes', operational_mode: 'Operational mode',
    router_policy: 'Routing', rpc_cluster: 'Clusters', tenancy: 'People and workspaces', update: 'Updates', wireguard: 'WireGuard',
};

/** What a change record holds, as text: "every_seconds: 600 → 3600". Of a value before and after, only what differs. */
function whatChanged(detail) {
    const text = (v) => (v === null || v === undefined ? 'none' : typeof v === 'object' ? JSON.stringify(v) : String(v));
    const isObject = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
    if (!('previous' in detail && 'now' in detail)) return Object.entries(detail).map(([k, v]) => `${k}: ${text(v)}`);
    const { previous, now } = detail;
    if (!isObject(previous) || !isObject(now)) return [`${text(previous)} → ${text(now)}`];
    return [...new Set([...Object.keys(previous), ...Object.keys(now)])]
        .filter((k) => text(previous[k]) !== text(now[k]))
        .map((k) => `${k}: ${text(previous[k])} → ${text(now[k])}`);
}

let olderChanges = []; // the pages before the one on the screen, the newest first

const loadChanges = () => { olderChanges = []; return showChanges(); };

const showChanges = (before) => fill('changes-list', async () => {
    const query = new URLSearchParams({ limit: 50 });
    if (byId('changes-part').value) query.set('domain', byId('changes-part').value);
    if (before) query.set('before', before);
    const r = await askCoordinator('GET', `/audit?${query}`);
    if (!r.ok) throw new Error(r.error || (r.data && typeof r.data.detail === 'string' ? r.data.detail : `HTTP ${r.status}`));
    const { changes, next } = r.data;
    const newer = () => { olderChanges.pop(); return showChanges(olderChanges.at(-1)); };
    const older = () => { olderChanges.push(next); return showChanges(next); };
    return [
        changes.length ? table(['When', 'Part', 'What', 'By'], changes.map((c) => [
            new Date(c.changed_at).toLocaleString(),
            PARTS[c.domain] || c.domain,
            [h('strong', {}, c.action.replaceAll('_', ' ')), ` ${c.target_name || c.target}`, whatChanged(c.detail).map((line) => h('div', { class: 'hint' }, line))],
            c.changed_by_name || c.changed_by || '—',
        ])) : note('Nothing was changed here yet.'),
        h('div', { class: 'row' },
            olderChanges.length > 0 && h('button', { class: 'btn btn-secondary', click: newer }, 'Newer'),
            next && h('button', { class: 'btn btn-secondary', click: older }, 'Older')),
    ];
});
byId('changes-part').append(h('option', { value: '' }, 'Everything'),
    ...Object.entries(PARTS).sort((a, b) => a[1].localeCompare(b[1])).map(([value, name]) => h('option', { value }, name)));
byId('changes-part').addEventListener('change', loadChanges);
const recordPanel = auditCheck(askCoordinator, PARTS); // whether it is as it was written (#621)
byId('audit-check').replaceWith(recordPanel);

// -----------------------------------------------------------------------------
// The log: what a backup, a restore or a test says while it runs
// -----------------------------------------------------------------------------
function appendLog(line) {
    const log = byId('log-terminal');
    log.classList.add('open');
    log.append(`${line}\n`);
    log.scrollTop = log.scrollHeight;
}

/** Runs something that takes a while and shows each line as it comes. */
async function follow(path, body = {}) {
    byId('log-terminal').replaceChildren();
    const reader = (await request(path, body)).body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = '';
    for (let part = await reader.read(); !part.done; part = await reader.read()) {
        const events = (rest + part.value).split('\n\n');
        rest = events.pop(); // the last one may not be complete yet
        for (const e of events) if (e.startsWith('data: ')) appendLog(e.slice(6));
    }
    await loadBackups();
}

// -----------------------------------------------------------------------------
// Backups
// -----------------------------------------------------------------------------
async function loadBackups() {
    const backups = await ask('/admin/api/backups');
    byId('backup-list').replaceChildren(...(backups.length ? backups.map((b) => h('div', { class: 'backup-item' },
        h('div', {},
            h('div', { class: 'backup-name' }, b.name),
            h('div', { class: 'backup-meta' }, `${(b.size / 1024 / 1024).toFixed(2)} MB • ${new Date(b.created * 1000).toLocaleString()}`)),
        h('button', { class: 'btn btn-secondary', click: () => say(() => restore(b.path)) }, 'Restore'))) : [note('No backups found.')]));
    byId('restore-select').replaceChildren(...(backups.length
        ? backups.map((b) => h('option', { value: b.path }, b.name))
        : [h('option', { value: '' }, 'No backups')]));
}

// -----------------------------------------------------------------------------
// The recovery kit (#240)
// -----------------------------------------------------------------------------
const KIT_COMMAND = './scripts/recovery-kit.sh create';
const KIT_GUIDE = 'docs/developer/backup-and-restore.md'; // in the NETTRADES folder: it is there without the internet too

/** When the last kit was made, and what to do when there is none or it is out of date. */
async function loadRecoveryKit() {
    const r = await askCoordinator('GET', '/recovery-kit');
    const box = byId('recovery-kit');
    if (!r.ok) {
        box.replaceChildren(note("The Coordinator can't say when the last recovery kit was made."));
        return;
    }
    const time = (t) => new Date(t).toLocaleString();
    const { state, last_kit_at: made, keys_changed_at: changed } = r.data;
    const text = {
        none: 'No recovery kit yet.',
        outdated: `Last recovery kit: ${made && time(made)}. The key files changed after it, on ${changed && time(changed)}, so it is out of date.`,
        current: `Last recovery kit: ${made && time(made)}.`,
    }[state];
    box.replaceChildren(h('p', { class: state === 'current' ? '' : 'kit-warning' }, state === 'current' ? '✅ ' : '⚠️ ', text));
    if (state !== 'current') {
        box.append(h('p', {}, 'Make a new one on the Coordinator, in the NETTRADES folder: ', h('code', {}, KIT_COMMAND)));
    }
    box.append(h('p', { class: 'hint' }, 'The guide, in the same folder: ', h('code', {}, KIT_GUIDE)));
}

async function restore(path) {
    if (path && confirm('WARNING: This will overwrite all existing data.')) await follow('/admin/api/restore', { backup_path: path });
}

async function loadRepository() {
    const d = await ask('/admin/api/backup/config');
    byId('repo-url').value = d.repository || '';
    byId('repo-schedule').value = d.schedule || '0 2 * * *';
}

let repositoryIsShown = false;
function openBackups() {
    say(loadBackups);
    say(loadRecoveryKit);
    // Only once: what somebody is typing there stays.
    if (!repositoryIsShown) say(async () => { await loadRepository(); repositoryIsShown = true; });
}

/** Tests something and says how it went. */
async function test(what, path) {
    appendLog(`[INFO] Testing ${what}…`);
    const d = await ask(path, {});
    appendLog(`[${d.ok ? 'SUCCESS' : 'ERROR'}] ${d.message}`);
}

// -----------------------------------------------------------------------------
// The buttons (data-do) and the tabs (data-tab)
// -----------------------------------------------------------------------------
const LISTS = { mode: modePanel.refresh, models: () => { modelPanel.refresh(); return loadRatings(); }, people: () => { workspacesPanel.refresh(); return peoplePanel.refresh(); }, keys: keysPanel.refresh, fairness: fairnessPanel.refresh, connections: () => { mailPanel.refresh(); return connectionsPanel.refresh(); }, conversations: () => { accessPanel.refresh(); return conversationsPanel.refresh(); }, updates: updatesPanel.refresh, usage: usagePanel.refresh, experts: expertsPanel.refresh, containers: loadContainers, nodes: () => { tokensPanel.refresh(); nodesPanel.refresh(); return loadNodes(); }, cluster: loadCluster, routing: loadRouting, jobs: loadJobs, changes: () => { recordPanel.refresh(); return loadChanges(); }, settings: () => { firstPagePanel.refresh(); return settingsPanel.refresh(); } };

const ACTIONS = {
    ...LISTS,
    'cluster-start': () => switchCluster('start'),
    'cluster-stop': () => switchCluster('stop'),
    backup: () => follow('/admin/api/backup/run'),
    'backup-remote': () => follow('/admin/api/backup/run?remote=true'),
    restore: () => restore(byId('restore-select').value),
    'test-repository': () => test('the repository connection', '/admin/api/backup/test'),
    'save-repository': async () => {
        await ask('/admin/api/backup/config', { repository: byId('repo-url').value, schedule: byId('repo-schedule').value });
        appendLog('[SUCCESS] Configuration saved.');
    },
    'test-voice': () => test('the ASR service', '/admin/api/voice/test'),
    'save-voice': async () => {
        await ask('/admin/api/voice/config', { service_url: byId('asr-url').value, model: byId('asr-model').value });
        appendLog('[SUCCESS] Voice config saved.');
    },
};

/** Does something, and writes in the log why it failed. */
async function say(action) {
    try { await action(); } catch (e) { appendLog(`[ERROR] ${e.message}`); }
}

function switchTab(id) {
    for (const n of document.querySelectorAll('.nav-item')) n.classList.toggle('active', n.dataset.tab === id);
    for (const t of document.querySelectorAll('.tab-content')) t.classList.toggle('active', t.id === `tab-${id}`);
    byId('page-title').textContent = document.querySelector('.nav-item.active').textContent;
    // A list is filled each time its tab opens.
    if (id === 'backup') openBackups();
    else if (id in LISTS) LISTS[id]();
}

for (const n of document.querySelectorAll('[data-tab]')) n.addEventListener('click', () => switchTab(n.dataset.tab));
// A link, such as one in a notification, can name the tab: /admin?tab=nodes.
const wanted = new URLSearchParams(location.search).get('tab');
if ([...document.querySelectorAll('[data-tab]')].some((n) => n.dataset.tab === wanted)) switchTab(wanted);
for (const b of document.querySelectorAll('[data-do]')) b.addEventListener('click', () => say(ACTIONS[b.dataset.do]));
