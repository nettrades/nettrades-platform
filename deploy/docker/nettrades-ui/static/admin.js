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
/* global h, ModeSwitch, ModelRule */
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
byId('tab-models').append(modelPanel);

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

/** Fills a list with what build() returns, or says why it can't. */
async function fill(id, build) {
    byId(id).replaceChildren(note('Loading…'));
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

const loadCluster = () => fill('cluster-list', async () => {
    const { cluster } = await ask('/admin/api/cluster');
    const c = cluster || {};
    const layers = Object.values(c.layer_assignment || {});
    return [
        h('div', { class: 'card-head' },
            h('h3', {}, `🕸️ ${c.name || 'Demo Cluster'}`),
            h('button', { class: 'btn btn-primary', click: relaunchCluster }, '🚀 Relaunch Cluster')),
        ...(layers.length ? [
            h('h4', {}, 'Layer Assignment'),
            table(['Hostname', 'RPC Address', 'Layers', 'Share'], layers.map((v) => [
                v.hostname || '—', `${v.wg_ip}:${v.rpc_port}`, `${v.start_layer} → ${v.end_layer}`, `${(v.share * 100).toFixed(1)}%`,
            ]), [1]),
        ] : [note('No layer assignment recorded. Click "Relaunch Cluster" to populate.')]),
    ];
});

async function relaunchCluster() {
    if (!confirm('Are you sure you want to relaunch the RPC cluster? In-flight requests will be interrupted.')) return;
    await fill('cluster-list', async () => {
        const d = await ask('/admin/api/cluster/relaunch', {});
        if (!d.success) throw new Error('Relaunch failed');
        setTimeout(loadCluster, 2000);
        return note('✅ Cluster relaunched successfully. Refreshing…', 'done');
    });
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
const LISTS = { mode: modePanel.refresh, models: modelPanel.refresh, containers: loadContainers, nodes: loadNodes, cluster: loadCluster, routing: loadRouting };

const ACTIONS = {
    ...LISTS,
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
for (const b of document.querySelectorAll('[data-do]')) b.addEventListener('click', () => say(ACTIONS[b.dataset.do]));
