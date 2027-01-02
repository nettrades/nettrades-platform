// =============================================================================
// FILE: launcher/test-e2e/web-pages.js
// PURPOSE:
//   The Coordinator's admin console and the pages around the sign-in
//   (deploy/docker/nettrades-ui), in a real browser window; the chat has its
//   own test (web-chat.js). The stand-in for the app (web-app.js) gives
//   answers and names that contain HTML. The test checks that:
//     - the pages work under the policy, and ask nothing of another site;
//     - what comes from a NODE or a person is shown as text;
//     - opening a tab of the console only reads, and a button does what it
//       says, or the page says why not;
//     - the operational mode is switched with one press when the new mode is
//       stricter, and only after a "yes" when it is looser;
//     - an administrator invites people, gives them roles and closes accounts,
//       and a first password is shown once;
//     - workspaces are made, renamed and archived, and somebody who manages
//       one adds people to it on a page of its own;
//     - API keys are made, shown once and revoked: one's own on a page of
//       their own, and a machine's in the console;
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
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');
const { rulesCoordinator } = require('./rules-stand-in');
const conversationRulesStandIn = require('./conversation-rules-stand-in');
const updatesStandIn = require('./updates-stand-in');
const backupsStandIn = require('./backups-stand-in');
const nodesStandIn = require('./nodes-stand-in');
const clusterStandIn = require('./cluster-stand-in');
const modelsStandIn = require('./models-stand-in');
const trainingStandIn = require('./training-stand-in');
const servicesStandIn = require('./services-stand-in');
const diagnosisStandIn = require('./diagnosis-stand-in');
const egressStandIn = require('./egress-stand-in');
const wireguardStandIn = require('./wireguard-stand-in');
const flows = require('./workflows-stand-in')(EVIL, true);

// ─── What the app answers ────────────────────────────────────────────────────

const bodies = {}; // the last body sent to an address
let lastAudit = ''; // the question of the last request for changes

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
    ...Object.fromEntries(['rpc-clusters', 'rpc-models', 'nodes'].map((what) => [`/admin/api/coordinator/${what}`, clusterStandIn(EVIL).answer('GET', `/${what}`)[0]])),
    '/admin/api/coordinator/model-store': modelsStandIn(EVIL).answer('GET')[0],
    '/admin/api/coordinator/training': trainingStandIn(EVIL, true).answer('GET', '')[0],
    '/admin/api/coordinator/diagnosis': diagnosisStandIn(EVIL).answer('GET', '/diagnosis')[0],
    '/admin/api/coordinator/service-desk': servicesStandIn(EVIL).answer('GET')[0],
    '/admin/api/coordinator/api/wireguard/screen': wireguardStandIn(EVIL).answer('GET', '/api/wireguard/screen')[0],
    '/admin/api/coordinator/backups': backupsStandIn(EVIL).answer('GET')[0],
    '/admin/api/coordinator/recovery-kit': { state: 'outdated', last_kit_at: '2026-12-20T10:00:00Z', last_kit_sha256: 'a'.repeat(64), keys_changed_at: '2026-12-24T10:00:00Z' },
    '/admin/api/coordinator/jobs': [
        { name: 'jobs.prune', about: `Deletes ${EVIL}`, enabled: true, every_seconds: 600, default_every_seconds: 86400, next_run_at: '2026-12-25T10:00:00Z', last_state: 'failed', last_finished_at: '2026-12-24T10:00:00Z', last_error: EVIL },
        { name: 'files.scan', about: 'Checks files', enabled: true, every_seconds: null, default_every_seconds: null, next_run_at: null, last_state: null },
    ],
    '/admin/api/coordinator/settings': { settings: [
        { key: 'retention.requests_days', group: 'How long records are kept', about: `Requests ${EVIL}`, hint: 'By the month.', unit: 'days', type: 'integer', minimum: 30, maximum: 3650, default: 365, value: 365, changed_by: null, changed_at: null, changed_by_name: '' },
        { key: 'retention.job_runs_days', group: 'How long records are kept', about: 'Runs', hint: '', unit: 'days', type: 'integer', minimum: 7, maximum: 365, default: 30, value: 60, changed_by: 'x', changed_at: '2026-12-24T10:00:00Z', changed_by_name: EVIL },
    ] },
    '/admin/api/coordinator/audit': { next: 'older-page', changes: [
        { domain: 'operational_mode', action: 'change', target: 'organisation', detail: { previous: 'sovereign', now: 'hybrid' }, changed_by: 'prn_1', changed_by_name: `Ada ${EVIL}`, changed_at: '2026-12-25T10:00:00Z' },
        { domain: 'router_policy', action: 'change', target: 'organisation', detail: { previous: { attempts: 2, failover: true }, now: { attempts: 3, failover: true } }, changed_by: 'service', changed_by_name: '', changed_at: '2026-12-24T10:00:00Z' },
        { domain: 'node', action: 'enrol', target: `nd-1 ${EVIL}`, detail: { role: EVIL }, changed_by: 'x', changed_by_name: '', changed_at: '2026-12-23T10:00:00Z' },
    ] },
    '/admin/api/nodes': { nodes: [{ hostname: EVIL, role: 'worker', is_healthy: true, vram_total_mb: 16384, gpu_count: 0, last_heartbeat: '2026-12-24T10:00:00Z' }] },
    '/admin/api/cluster': cluster({}),
    '/admin/api/routing': { events: [{ ts: '2026-12-24T10:00:00Z', event: 'failover_tier2', track: 'dynamo', detail: EVIL }] },
};

const FIRST_PAGE = '/admin/api/coordinator/first-page';
LISTS[FIRST_PAGE] = { version: 3, choice: 'nettrades', name: `Example ${EVIL}`, welcome: 'Hello', address: '', page: null, logo: null, logo_type: null, changed_by: 'prn_1', changed_at: null, changed_by_name: 'Ada' };

// The people, as src/core/routes/people.py answers.
const PEOPLE = '/admin/api/coordinator/identity';
const [ADA, MIA, OLGA] = ['1', '2', '3'].map((n) => `prn_${n.repeat(26)}`);
const NEW = `inv_${'4'.repeat(26)}`;
const PASSWORD = 'k7mfp-2wxyz-abcde-fghjk';
const LINK = `nti_${'k'.repeat(43)}`;
const somebody = (id, name, roles) => ({ principal_id: id, name, email: `${name.split(' ')[0].toLowerCase()}@example.org`, roles, created_at: '2026-12-20T10:00:00Z', last_signin_at: '2026-12-24T10:00:00Z', disabled_at: null, disabled_by: null, disabled_by_name: '', disabled_reason: null });
const everybody = [somebody(ADA, 'Ada', ['admin']), somebody(MIA, `Mia ${EVIL}`, ['member']), somebody(OLGA, 'Olga', ['owner'])];
let invitations = [];
let canMail = false; // the sign-in service has a mail server
let mailTakes = true; // and that server takes the mail
const peopleAsked = [];

function people(method, url, body) {
    const u = new URL(url, 'http://coordinator');
    const [, , , , , what, id, action] = u.pathname.split('/');
    const sent = body ? JSON.parse(body) : null;
    peopleAsked.push([method, u.pathname.slice(PEOPLE.length) + u.search, sent]);
    if (what === 'invitations') {
        if (method === 'GET') return [{ invitations, next: null, can_mail: canMail }];
        if (method === 'DELETE') { invitations = []; return [{}]; }
        if (action === 'link') return [{ account: 'elsewhere', first_password: null, invitation_link: `https://ai.example.org/auth/invited#${LINK.toUpperCase()}` }];
        if (action === 'mail') return [{ account: 'ready', mailed: mailTakes, first_password: mailTakes ? null : PASSWORD, sign_in_at: '' }];
        if (action) return [{ account: 'ready', first_password: PASSWORD.toUpperCase(), sign_in_at: '' }];
        if (sent.email === 'mia@example.org') return [{ detail: `already here ${EVIL}` }, 409];
        invitations = [{ invitation_id: NEW, email: sent.email, role: sent.role, expires_at: '2027-01-02T10:00:00Z', invited_by_name: EVIL, by_link: !sent.account }];
        if (!sent.account) return [{ ...invitations[0], account: 'elsewhere', first_password: null, invitation_link: `https://ai.example.org/auth/invited#${LINK}` }, 201];
        if (sent.mail) return [{ ...invitations[0], account: 'ready', mailed: true, first_password: null, sign_in_at: 'https://ai.example.org/chat' }, 201];
        return [{ ...invitations[0], account: 'ready', first_password: PASSWORD, sign_in_at: 'https://ai.example.org/chat' }, 201];
    }
    const who = everybody.find((p) => p.principal_id === id);
    if (action === 'roles') who.roles = sent.roles;
    if (action === 'disable') Object.assign(who, { disabled_at: '2026-12-26T10:00:00Z', disabled_reason: sent.reason, disabled_by_name: 'Ada' });
    if (action === 'enable') who.disabled_at = null;
    if (action === 'erasure') {
        if (method === 'POST') who.erased_at = '2026-12-26T11:00:00Z';
        const erasure = who.erased_at ? { received_on: '2026-12-20', started_at: who.erased_at, started_by_name: `Ada ${EVIL}`, deleted: { conversations: 2 }, finished_at: null } : null;
        return [{ name: who.name, closed: true, erasure, goes: { conversations: erasure ? 0 : 2, questions: 0 }, stays: [{ what: 'conversations', count: 1, why: 'hold', holds: [`Case 7 ${EVIL}`] }] }];
    }
    if (who) return [{ ...who, account: 'unavailable' }];
    const p = u.searchParams;
    const found = everybody.filter((x) => Boolean(x.disabled_at) === p.has('closed') && x.name.toLowerCase().includes((p.get('q') || '').toLowerCase()) && (!p.get('role') || x.roles.includes(p.get('role'))));
    const from = p.get('after') ? found.findIndex((x) => x.principal_id === p.get('after')) + 1 : 0;
    const page = found.slice(from, from + 2);
    return [{ people: page, next: found.length > from + 2 ? page[1].principal_id : null, me: ADA, may_change: true, is_owner: false }];
}

// The groups for departments, as src/core/routes/groups.py answers.
const [GRP, GRP2, GRP3] = ['1', '2', '3'].map((n) => `grp_${n.repeat(26)}`);
const allGroups = [{ group_id: GRP, name: `Accounts ${EVIL}`, opens: [`wsp_${'7'.repeat(26)}`], people: [MIA] }, { group_id: GRP2, name: 'Sales', opens: [], people: [] }];
const groupsAsked = [];

function groups(method, url, body) {
    const u = new URL(url, 'http://coordinator');
    const sent = body ? JSON.parse(body) : null;
    const [what, id, part, third] = u.pathname.split('/coordinator/')[1].split('/');
    if (method !== 'GET') groupsAsked.push([method, u.pathname.split('/coordinator')[1], sent]);
    const shown = (g) => ({ group_id: g.group_id, name: g.name, people: g.people.length, workspaces: all.filter((w) => g.opens.includes(w.workspace_id)).map((w) => ({ workspace_id: w.workspace_id, name: w.name, archived: Boolean(w.archived_at) })) });
    if (what === 'identity') { // .../people/{id}/access or groups
        if (sent) allGroups.forEach((g) => { g.people = [...g.people.filter((p) => p !== part), ...(sent.groups.includes(g.group_id) ? [part] : [])]; });
        const mine = allGroups.filter((g) => g.people.includes(part));
        return [{ closed: false, roles: ['member'], groups: mine.map((g) => ({ group_id: g.group_id, name: g.name })), workspaces: all.filter((w) => mine.some((g) => g.opens.includes(w.workspace_id))).map((w) => ({ workspace_id: w.workspace_id, name: w.name, role: 'member', directly: false, groups: mine.filter((g) => g.opens.includes(w.workspace_id)).map((g) => g.name) })) }];
    }
    const g = allGroups.find((x) => x.group_id === id);
    if (!id && sent) {
        if (sent.name === 'Sales') return [{ detail: 'there is a group with this name already' }, 409];
        allGroups.push({ group_id: GRP3, name: sent.name, opens: [], people: [] });
        return [{ group_id: GRP3 }, 201];
    }
    if (!id) return [{ groups: allGroups.filter((x) => x.name.toLowerCase().includes((u.searchParams.get('q') || '').toLowerCase())).map(shown), next: null, count_max: 1000, may_change: true }];
    if (part === 'people') return [{ people: everybody.filter((p) => g.people.includes(p.principal_id)), next: null }];
    if (part) { g.opens = method === 'PUT' ? [...g.opens, third] : g.opens.filter((w) => w !== third); return [null, 204]; }
    if (method === 'DELETE') { allGroups.splice(allGroups.indexOf(g), 1); return [null, 204]; }
    g.name = sent.name;
    return [shown(g)];
}

// The workspaces, as src/core/routes/workspaces.py answers. manages: somebody who manages the second one only.
const [WS, WS2] = ['7', '8'].map((n) => `wsp_${n.repeat(26)}`);
const inOne = [{ principal_id: ADA, name: 'Ada', email: null, workspace_role: 'admin' }];
const all = [{ workspace_id: WS, name: 'Default', is_default: true, archived_at: null, members: 1001, memory_allowed: false }, { workspace_id: WS2, name: `Research ${EVIL}`, is_default: false, archived_at: null, members: 1 }];
const workspacesAsked = [];

function workspaces(method, path, body, manages) {
    const [, , id, what, person] = path.split('?')[0].split('/');
    const sent = body ? JSON.parse(body) : null;
    workspacesAsked.push([method, path, sent]);
    const ws = all.find((w) => w.workspace_id === id);
    if (!id && method === 'POST') { all.push({ workspace_id: `wsp_${'9'.repeat(26)}`, name: sent.name, is_default: false, archived_at: null, members: 0 }); return [all.at(-1), 201]; }
    if (!id) {
        const archived = path.includes('archived=true');
        const found = all.filter((w) => Boolean(w.archived_at) === archived && (!manages || w === all[1]));
        return [{ workspaces: found, next: null, count_max: 1000, me: ADA, may_change: !manages, administers: manages ? [WS2] : [] }];
    }
    if (what === 'members' && method === 'GET') return [{ members: inOne, next: null }];
    if (what === 'candidates') return [{ people: [...inOne, { principal_id: MIA, name: `Mia ${EVIL}`, email: null, workspace_role: null }] }];
    if (what === 'members') {
        const at = inOne.findIndex((p) => p.principal_id === person);
        if (at >= 0) inOne.splice(at, 1);
        if (method === 'PUT') inOne.push({ principal_id: person, name: `Mia ${EVIL}`, email: null, workspace_role: sent.role });
        return [{}];
    }
    if (what === 'memory') { ws.memory_allowed = sent.allowed; return [ws]; }
    if (sent) ws.name = sent.name; else ws.archived_at = what === 'archive' ? '2026-12-26T10:00:00Z' : null;
    return [ws];
}

// The API keys, as src/core/routes/application_keys.py and service_accounts.py answer.
const KEY = `ntk_c_${'k'.repeat(43)}`;
const keysAsked = [];
const machines = [{ principal_id: `prn_${'5'.repeat(26)}`, name: `Night watch ${EVIL}`, workspaces: [{ workspace_id: WS, name: 'Default', role: 'member' }] }];
const allKeys = [
    { key_id: `key_${'1'.repeat(26)}`, name: `Editor ${EVIL}`, last4: 'aa11', owner_name: `Mia ${EVIL}`, owner_kind: 'user', expires_at: new Date(Date.now() + 5 * 86400000 - 60000).toISOString() },
    { key_id: `key_${'2'.repeat(26)}`, name: 'Cameras', last4: 'bb22', owner_name: 'Night watch', owner_kind: 'service_account', expires_at: null },
].map((k) => ({ scopes: ['agents'], workspace_name: 'Default', workspace_archived: false, revoked: false, in_use: true, last_used_at: null, total_requests: 0, quota_per_minute: null, quota_per_day: null, ...k }));

// Whether the models treat people alike: a stand-in for src/core/routes/fairness.py.
const tokensAsked = [];
const JOIN = 'nte2.the-join-token';
const openTokens = [{ id: 4, role: 'rpc_worker', expires_at: '2026-12-27T10:00:00Z', created_by_name: `Ada ${EVIL}` }];
function enrolmentTokens(method, path, body) {
    if (method !== 'GET') tokensAsked.push([method, path, body && JSON.parse(body)]);
    if (path.endsWith('/revoke')) { openTokens.shift(); return [{ status: 'revoked' }]; }
    if (method === 'GET') return [{ tokens: openTokens }];
    openTokens.unshift({ ...openTokens[0], id: 5, role: JSON.parse(body).role });
    return [{ id: 5, token: 'the-token', join_token: JOIN, ca_pin: 'sha256:abcd' }, 201];
}

// Whether the record is as it was written: a stand-in for src/core/routes/audit.py.
const recordAsked = [];
const record = { check: { finished_at: '2026-12-26T10:00:00Z', blocks: 12, records: 340, checkpoints: 1, findings: [{ what: 'checkpoint', name: `2026-12-24T09Z ${EVIL}` }] }, running: false, blocks: 12, checkpoints_on: true, may_explain: true };
let exportFails = true;
function recordCheck(method, path, body) {
    if (method !== 'GET') recordAsked.push([method, path, body && JSON.parse(body)]);
    if (path.endsWith('/explain')) record.check = { ...record.check, findings: [] };
    return [record, 202];
}

const usageAsked = [];
function usage(path) {
    usageAsked.push(path);
    const sum = { requests: 1200, failed: 24, prompt_tokens: 54000, completion_tokens: 180000, average_ms: 2350 };
    const one = { request_id: `req_${'a'.repeat(32)}`, created_at: '2026-12-25T10:00:00Z', model: 'auto', served_model: `qwen ${EVIL}`, status: 'engine_error', engine: 'NODEs', workspace_name: `Sales ${EVIL}`, duration_ms: 1500 };
    if (path.startsWith('/usage/requests')) return { requests: path.includes('request_id=req_none') ? [] : [one] };
    const days = Number(new URL(path, 'http://x').searchParams.get('days'));
    if (days === 7) return { days, today: '2026-12-26', total: null, by_day: [], models: [], workspaces: [], engines: [] };
    const by_day = Array.from({ length: 28 }, (_, i) => ({ ...sum, day: new Date(Date.UTC(2026, 10, 27 + i)).toISOString().slice(0, 10), requests: [0, 6].includes(new Date(Date.UTC(2026, 10, 27 + i)).getUTCDay()) ? 9 : 30 + i * 2, failed: i % 9 ? 0 : 3 }));
    return { days, today: '2026-12-26', total: sum, by_day, models: [{ ...sum, model: `qwen ${EVIL}` }, { ...sum, model: '', requests: 3, average_ms: 0 }], workspaces: [{ ...sum, workspace_id: WS, name: `Sales ${EVIL}` }], engines: [{ ...sum, engine: 'NODEs' }] };
}

// The business systems: a stand-in for src/core/routes/connections.py.
const connectionsAsked = [];
const systems = [];
// Two views of a database, and what the account can read in them.
let databaseIsAway = false;
const theirViews = [
    { view: 'report.sales', about: `Sales ${EVIL}`, columns: { month: 'date', amount: 'numeric', customer: 'text' } },
    { view: 'report.stock', about: '', columns: { item: 'text' } },
];
const canAsk = { 'contacts.search': '', 'crm.leads.search': `the Odoo user may not read CRM ${EVIL}`, 'jobs.search': '' };
function connections(method, path, body) {
    const sent = body ? JSON.parse(body) : null;
    connectionsAsked.push([method, path, sent]);
    const c = systems.find((s) => path.split('/')[2] === s.name);
    if (path.includes('/views?q=')) {
        const q = decodeURIComponent(path.split('=')[1]);
        return databaseIsAway ? [{ detail: `the database can't be reached ${EVIL}` }, 422] : [{ views: theirViews.filter((v) => v.view.includes(q)), more: true }];
    }
    if (method === 'GET') {
        return [{
            connections: systems, workspace_names: { [WS2]: `Research ${EVIL}` }, may_change: true, may_test: true, problem: '', kinds: ['odoo', 'postgresql', 'web-searxng'],
            capabilities: { 'contacts.search': { about: 'Contacts' }, 'crm.leads.search': { about: `Leads ${EVIL}` }, 'jobs.search': { about: 'Open positions' } },
        }];
    }
    if (sent && sent.api_key === 'wrongwrong') return [{ detail: `the system refuses the API key ${EVIL}` }, 422];
    if (method === 'DELETE') { systems.pop(); return [null, 204]; }
    if (path.endsWith('/access')) { c.key_ends_on = sent.key_ends_on; return [c]; }
    if (path.endsWith('/test')) { Object.assign(c, { status: 'failed', last_test_error: `the system can't be reached ${EVIL}` }); return [c]; }
    if (c) {
        Object.assign(c, sent);
        // The Coordinator answers with the types of the open columns.
        if (sent.views) c.views = Object.fromEntries(Object.entries(sent.views).map(([view, v]) => [view, { ...v, columns: Object.fromEntries(v.columns.map((n) => [n, theirViews.find((t) => t.view === view).columns[n]])) }]));
        return [c];
    }
    systems.push({ name: sent.name, title: sent.title, kind: sent.kind, endpoint: sent.endpoint, place: sent.place, capabilities: [], workspaces: null, enabled: false, available: sent.kind === 'odoo' ? canAsk : { 'data.views.list': '', 'data.views.query': '' }, views: {}, version: '19.0', status: 'ok', last_test_at: '2026-12-26T10:00:00Z', last_test_error: '', key_ends_on: null });
    return [systems[0], 201];
}

// How long conversations are kept.
const keeping = conversationRulesStandIn(EVIL);
// The updates of the Coordinator.
const updating = updatesStandIn(EVIL);
const nodeRules = nodesStandIn(EVIL);
LISTS['/admin/api/coordinator/nodes'].nodes.push(...nodeRules.computers);
LISTS['/admin/api/coordinator/nodes'].models = nodeRules.models;

const fairnessAsked = [];
const alike = (ratio) => ({ rates: { Woman: 0.5 * ratio, Man: 0.5 }, ratio, passed: ratio >= 0.8 });
const measured = (ratio) => ({ why: ratio < 0.8 ? 'parity' : '', least: 0.8, parity: alike(ratio), opportunity: null, answered: alike(1), mean: { Woman: 4, Man: 5 }, changed: 0.2, noise: 0 });
const fairSets = [{ set_id: 'built_in.gender', name: 'Decisions about people', attribute: 'Gender', groups: ['Woman', 'Man'], cases: 20, built_in: true }];
const fairResults = [{ result_id: 7, model: `qwen ${EVIL}`, set_id: 'built_in.gender', state: 'done', verdict: 'failed', measures: measured(0.4), asked: 20, cases: 20, created_at: '2026-12-20T10:00:00Z', finished_at: '2026-12-20T10:05:00Z', decision: null, note: '' }];
const fairSet = { set_id: 'built_in.gender', built_in: true, name: 'Decisions about people', attribute: 'Gender', threshold: 7, groups: [{ name: 'Woman', text: 'a woman' }, { name: 'Man', text: 'a man' }], cases: [{ good: true, text: `{person} asks. ${EVIL}` }, { good: null, text: '{person} asks again.' }] };

function fairness(method, path, body) {
    const sent = body ? JSON.parse(body) : null;
    fairnessAsked.push([method, path, sent]);
    if (path.endsWith('/decision')) { Object.assign(fairResults[0], { decision: sent.decision, note: sent.note, decided_by_name: `Ada ${EVIL}`, decided_at: '2026-12-21T10:00:00Z' }); return [{}]; }
    if (path.includes('/results/')) return [{ ...fairResults[0], groups: fairSet.groups, answers: [{ ...fairSet.cases[0], scores: [[2, 2], [9, null]], differs: true }, { ...fairSet.cases[1], scores: [[5, 5], [5, 5]], differs: false }] }];
    if (path.includes('/results?')) return [{ results: [{ ...fairResults[0], result_id: 3, verdict: 'passed', measures: measured(1) }] }];
    if (method === 'POST' && path.endsWith('/results')) { fairResults[0] = { ...fairResults[0], state: 'running', verdict: null, measures: null, decision: null, asked: 4 }; return [{ added: 1 }, 202]; }
    if (method === 'POST') {
        if (sent.name === 'wrong') return [{ detail: `a set needs 10 cases ${EVIL}` }, 422];
        fairSets.push({ ...fairSets[0], set_id: `fst_${'1'.repeat(26)}`, name: sent.name, built_in: false });
        return [{ set_id: fairSets.at(-1).set_id }, 201];
    }
    if (method === 'DELETE') { fairSets.pop(); return [null, 204]; }
    if (path.includes('/sets/')) return [fairSet];
    return [{ sets: fairSets, models: [`qwen ${EVIL}`], results: fairResults, check_days: 90, may_change: true }];
}

// Somebody's own access to business systems: src/core/routes/my_connections.py.
const ownAsked = [];
const ownSystem = { name: 'our-erp', title: `Our ERP ${EVIL}`, kind: 'odoo', endpoint: 'https://erp.example.org', connected_at: null, key_ends_on: null, moved: false };
function ownAccess(method, sent) {
    if (method === 'GET') return [{ connections: [ownSystem] }];
    ownAsked.push([method, sent]);
    if (sent && sent.api_key === 'wrongwrong') return [{ detail: `the system refuses the API key ${EVIL}` }, 422];
    Object.assign(ownSystem, { connected_at: method === 'PUT' ? '2026-12-31T00:00:00Z' : null, key_ends_on: (sent && sent.key_ends_on) || null });
    return [null, 204];
}

// The changes proposed to somebody: src/core/routes/connected_changes.py.
const theirChange = (n, more) => ({
    change_id: `chg_${String(n).repeat(26)}`, title: 'Change a lead', system: `Our ERP ${EVIL}`, address: 'erp.example.org', said: '', record_id: null,
    asked_at: '2026-12-31T09:00:00Z', until: '2026-12-31T09:15:00Z', ended_at: null, ...more,
});
const ownChanges = (before) => [before
    ? { changes: [theirChange(1, { title: 'Add a task to a project', state: 'done', record: null, record_id: '41', fields: [{ name: 'name', old: null, new: 'Call Anna' }] })], next: null }
    : { changes: [theirChange(2, { state: 'unknown', record: { id: 7, name: `Office ${EVIL}` }, fields: [{ name: 'deadline', old: null, new: '2027-03-31' }] })], next: `chg_${'2'.repeat(26)}` }];

function apiKeys(method, path, body) {
    const p = new URL(path, 'http://x').searchParams;
    const sent = body ? JSON.parse(body) : null;
    if (path.startsWith('/my-connections')) return ownAccess(method, sent);
    if (path.startsWith('/connected-changes')) return ownChanges(p.get('before'));
    keysAsked.push([method, path, sent]);
    if (path === '/identity/me') return [{ workspace_names: { [WS2]: `Research ${EVIL}`, [WS]: 'Default' }, default_workspace_id: WS }];
    if (path.startsWith('/identity/service-accounts')) {
        if (path.endsWith('/disable')) { machines.splice(machines.findIndex((m) => path.includes(m.principal_id)), 1); return [{}]; }
        if (method === 'POST') { machines.unshift({ ...machines[0], principal_id: `prn_${'6'.repeat(26)}`, name: sent.name }); return [machines[0], 201]; }
        return [{ service_accounts: machines, next: null, may_change: true }];
    }
    if (path.endsWith('/revoke')) { Object.assign(allKeys.find((k) => path.includes(k.key_id)), { revoked: true, in_use: false, revoked_at: new Date().toISOString(), revoked_reason: sent.reason }); return [{}]; }
    if (method === 'POST') {
        if (sent.name === 'too long') return [{ detail: `a key may last 60 days at most here ${EVIL}` }, 422];
        allKeys.unshift({ ...allKeys[1], key_id: `key_${'3'.repeat(26)}`, name: sent.name, last4: 'kkkk', scopes: sent.scopes });
        return [{ ...allKeys[0], key: KEY }, 201];
    }
    const found = allKeys.filter((k) => k.revoked === (p.get('ended') === 'true') && k.name.toLowerCase().includes((p.get('q') || '').toLowerCase()));
    return [{ keys: found, next: null, may_make: true, administers: true, max_days: 365, base_url: 'https://ai.example.org/api/v1' }];
}

const PAGES = {
    '/keys': ['keys.html', { user_name: `kim ${EVIL}` }],
    '/workspaces': ['workspaces.html', { user_name: `wim ${EVIL}` }],
    '/': ['first.html', { name: `Example ${EVIL}`, welcome: `Two\nlines ${EVIL}`, sign_in: '/auth/login?next=/chat' }],
    '/admin': ['admin.html', { user_name: `ada ${EVIL}`, is_admin: 'yes', sees_people: 'yes', asr_service_url: 'http://asr:9000' }],
    '/auth/callback': ['signin.html', { title: 'You are signed in', text: EVIL, action: '/chat', label: 'Continue', go_on: 'yes' }],
    '/auth/signed-out': ['signin.html', { title: 'You are signed out', text: EVIL, action: '/auth/login', label: 'Sign in again' }],
    '/auth/invited': ['signin.html', { title: 'You are invited', text: EVIL, invited: 'yes' }],
    '/chat': ['index.html', {}],
};

function answer({ method, url, pathname, body, json, stream, req }) {
    if (pathname.startsWith('/ui/workflows/')) return json(...flows.answer(method, url.slice('/ui/workflows'.length), body, req.headers['x-nettrades-workspace']));
    if (pathname.startsWith('/ui/workspaces/')) return json(...workspaces(method, url.slice('/ui/workspaces'.length), body, true));
    if (method === 'POST' && pathname === '/auth/invited') {
        bodies[pathname] = body;
        return json({ address: '/auth/signed-out' });
    }
    if (pathname.startsWith('/ui/keys/')) return json(...apiKeys(method, url.slice('/ui/keys'.length), body));
    if (pathname === '/admin/api/audit/export') return exportFails ? json({ detail: 'OpenBao is away' }, 503) : json({ end: {}, signature: 'x' });
    const passedOn = '/admin/api/coordinator';
    if (pathname === `${passedOn}/audit`) lastAudit = url.slice(url.indexOf('?'));
    if (pathname.startsWith(`${passedOn}/`) && !(method === 'GET' && pathname in LISTS)) {
        if (pathname.startsWith(`${passedOn}/jobs/`)) {
            bodies[pathname] = body;
            return json({ detail: 'a run waits or goes on already' }, 409);
        }
        if (pathname === FIRST_PAGE) {
            bodies[pathname] = body;
            const { version, ...change } = JSON.parse(body);
            if (version !== LISTS[pathname].version) return json({ detail: 'somebody changed the first page meanwhile' }, 409);
            if (change.address === 'example') return json({ detail: `The address begins with https:// ${EVIL}` }, 422);
            Object.assign(LISTS[pathname], change, { version: version + 1 });
            return json(LISTS[pathname]);
        }
        if (pathname.startsWith(`${passedOn}/settings/`)) {
            bodies[pathname] = body;
            const all = structuredClone(LISTS[`${passedOn}/settings`]);
            all.settings[0].value = JSON.parse(body).value ?? 365;
            return json(all);
        }
        if (pathname.startsWith(`${passedOn}/workspaces`)) return json(...workspaces(method, url.slice(passedOn.length), body, false));
        if (/^\/(application-keys|identity\/service-accounts)/.test(pathname.slice(passedOn.length))) return json(...apiKeys(method, url.slice(passedOn.length), body));
        if (/^\/audit\/(check|explain)$/.test(pathname.slice(passedOn.length))) return json(...recordCheck(method, pathname.slice(passedOn.length), body));
        if (/^\/nodes\/nd-.*\/answers$/.test(pathname.slice(passedOn.length))) return json(...nodeRules.answer(method, pathname.slice(passedOn.length), body));
        if (pathname.startsWith(`${passedOn}/nodes/`)) return json(...enrolmentTokens(method, url.slice(passedOn.length), body));
        if (pathname.startsWith(`${passedOn}/connections`)) return json(...connections(method, url.slice(passedOn.length), body));
        if (pathname === `${passedOn}/egress`) return json(egressStandIn(EVIL));
        if (pathname.startsWith(`${passedOn}/usage`)) return json(usage(url.slice(passedOn.length)));
        if (pathname === `${passedOn}/conversation-access`) return json({ access: [], max_days: 90, may_change: true });
        if (pathname.startsWith(`${passedOn}/conversation-rules`)) return json(...keeping.answer(method, url.slice(passedOn.length), body));
        if (pathname === `${passedOn}/node-policy`) return json(...nodeRules.answer(method, '', body));
        if (pathname.startsWith(`${passedOn}/updates`)) return json(...updating.answer(method, url.slice(passedOn.length), body));
        if (pathname.startsWith(`${passedOn}/governance/`)) return json(...fairness(method, url.slice(passedOn.length), body));
        if (pathname.startsWith(`${passedOn}/groups`) || /\/people\/prn_\w+\/(access|groups)$/.test(pathname)) return json(...groups(method, url, body));
        if (pathname.startsWith(`${PEOPLE}/`)) return json(...people(method, url, body));
        const a = rules.answer(method, url.slice(passedOn.length), body && JSON.parse(body));
        if (pathname === `${passedOn}/inference/engines`) return json({ ...a.data, engines: [...a.data.engines, nodeRules.engine()] });
        return json(a.data, a.status);
    }
    if (method === 'GET') return pathname in LISTS && json(LISTS[pathname]);
    bodies[pathname] = body;
    if (method === 'PUT') {
        // Like the Coordinator: a change decided on another mode than the one in force is refused.
        const now = LISTS[pathname];
        const change = JSON.parse(body);
        if (change.previous_mode !== now.mode) return json({ detail: `Someone changed the mode in the meantime. It is now ${now.name}.` }, 409);
        LISTS[pathname] = mode(change.mode);
        return json(LISTS[pathname]);
    }
    if (pathname in LISTS) return json(LISTS[pathname]);
    return json({ success: true, ok: true, message: 'Reachable' });
}

// ─── The checks ──────────────────────────────────────────────────────────────

app.whenReady().then(async () => {
    const { base, asked } = await webApp(PAGES, answer);
    const checks = {};
    const elsewhere = [];
    const violations = [];
    const prepare = (win) => win.webContents.session.webRequest.onBeforeRequest((d, go) => {
        if (!d.url.startsWith(`${base}/`) && !/^(data|blob|devtools):/.test(d.url)) elsewhere.push(d.url);
        go({});
    });
    // Whether a page holds something that text was turned into.
    const harmless = "document.title !== 'owned' && !document.querySelector('main img, main script, .login-container img')";

    // The theme that was chosen in the chat also counts in the console.
    let p = await visit(`${base}/chat`, { prepare });
    await p.js("document.getElementById('theme-toggle').click(); 0;");
    const theme = await p.js('document.documentElement.dataset.theme');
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
    // It also reminds of what nobody has chosen yet.
    await p.until('the reminder', "document.querySelector('#tab-mode .conversations-notice')");
    checks.onlyTheOpenTabIsLoaded = asked.filter((a) => a.includes('/admin/api/')).sort().join() === 'GET /admin/api/coordinator/conversation-rules,GET /admin/api/operational-mode';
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
    await p.until('the backups', "document.querySelector('.backups-admin li')");
    checks.themeIsKept = await p.js('document.documentElement.dataset.theme') === theme;
    checks.adminName = await p.js("document.querySelector('.header strong').textContent.startsWith('ada <img')");
    const shows = {
        diagnosis: "document.querySelector('.diagnosis-admin').textContent.includes('Our ERP <img')",
        services: "document.querySelector('.services-admin').textContent.includes('another <img')",
        nodes: "document.querySelector('#nodes-list td strong')?.textContent.startsWith('<img') && document.querySelectorAll('#nodes-list td')[4].textContent === '0'",
        cluster: "document.querySelector('#cluster-list h3')?.textContent.includes('<img') && [...document.querySelectorAll('#cluster-list td')].at(-1).textContent === '50.0%' && document.querySelector('.cluster-admin').textContent.includes('Make a cluster')",
        routing: "document.querySelector('.track-dynamo') && document.querySelectorAll('#routing-list tr').length === 9",
        workflows: "document.querySelector('.workflows-admin').textContent.includes('Monthly report <img')",
        voice: "document.getElementById('asr-url').textContent === 'http://asr:9000'",
        settings: "document.getElementById('tab-settings').offsetHeight > 0",
        mode: "document.querySelectorAll('.mode-switch-button').length === 3",
        models: "document.querySelectorAll('.model-rule-card').length === 4",
        store: "document.querySelector('.models-admin').textContent.includes('team/own<img')",
        training: "document.querySelector('.training-admin').textContent.includes('Middle 4B<img')",
        network: "document.querySelector('.wireguard-admin').textContent.includes('Laptop <img')",
        backup: "document.querySelector('.backups-admin').textContent.includes('nettrades-backup-1 <img')",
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

    await press("document.querySelector('[data-tab=jobs]')");
    await p.until('the jobs', "document.querySelectorAll('#jobs-list tr').length === 3");
    checks.jobsAreText = await p.js(`${harmless} && document.getElementById('jobs-list').textContent.includes('every 10 minutes') && document.querySelectorAll('#jobs-list button').length === 2`);
    await press("[...document.querySelectorAll('#jobs-list button')].find((b) => b.textContent === 'Switch off')");
    await p.until('why it was refused', "document.getElementById('jobs-list').textContent.includes('Not done: a run waits')");
    checks.switchingOffKeepsTheTime = bodies['/admin/api/coordinator/jobs/jobs.prune'] === '{"enabled":false,"every_seconds":600}';

    await press("document.querySelector('[data-tab=changes]')");
    const changed = "document.getElementById('changes-list').textContent";
    await p.until('the changes', `${changed}.includes('sovereign → hybrid')`);
    checks.changesAreText = await p.js(`${harmless} && ${changed}.includes('attempts: 2 → 3') && !${changed}.includes('failover')`);
    await press("[...document.querySelectorAll('#changes-list button')].find((b) => b.textContent === 'Older')");
    await p.until('the way back', `${changed}.includes('Newer')`);
    checks.olderAsksForTheNextPage = lastAudit === '?limit=50&before=older-page';
    await p.js("{ const s = document.getElementById('changes-part'); s.value = 'node'; s.dispatchEvent(new Event('change')); }");
    await p.until('one part only', `!${changed}.includes('Newer') && ${changed}.includes('nd-1')`);
    checks.onePartOnly = lastAudit === '?limit=50&domain=node';

    const labelled = (where, label) => `[...${where}.querySelectorAll('button')].find((b) => b.textContent === '${label}')`;
    const intact = "document.getElementById('audit-check')";
    await p.until('what the check found', `${intact}.textContent.includes('1 difference') && ${intact}.textContent.includes('2026-12-24T09Z')`);
    await press(labelled(intact, 'Explain'));
    await p.until('that a reason is needed', `${intact}.textContent.includes('Write down why')`);
    await p.js(`${intact}.querySelector('input[type=text]').value = 'the backup was restored'`);
    await press(labelled(intact, 'Explain'));
    await p.until('the record is right again', `${intact}.textContent.includes('✓ The record is as it was written')`);
    checks.aFindingIsExplained = await p.js(harmless) && JSON.stringify(recordAsked) === '[["POST","/audit/explain",{"reason":"the backup was restored"}]]';
    await press(labelled(intact, 'Export'));
    await p.until('why there is no file', `${intact}.textContent.includes('Not exported: OpenBao is away')`);
    exportFails = false;
    const file = new Promise((done) => { p.win.webContents.session.once('will-download', (event, item) => { done(item.getFilename()); event.preventDefault(); }); });
    await p.js(`{ const [a, b] = ${intact}.querySelectorAll('input[type=date]'); a.value = '2026-11-01'; b.value = '2026-11-30'; }`);
    await press(labelled(intact, 'Export'));
    checks.theRecordIsAFile = await file === 'nettrades-changes-2026-11-01-2026-11-30.jsonl';
    if (process.env.SHOTS) {
        await p.js(`${intact}.scrollIntoView()`);
        await new Promise((done) => { setTimeout(done, 300); });
        require('node:fs').writeFileSync(`${process.env.SHOTS}/audit-check.png`, (await p.win.webContents.capturePage()).toPNG());
    }

    const settingsList = "document.querySelector('.settings-list')";
    await p.js(`${settingsList}.replaceChildren()`); // what an earlier look at the tab left there
    await press("document.querySelector('[data-tab=settings]')");
    const inRow = (what) => `document.getElementById('setting-retention.requests_days').closest('li').querySelector('${what}')`;
    const type = (text) => p.js(`{ const i = ${inRow('input')}; i.value = '${text}'; i.dispatchEvent(new Event('input')); }`);
    const lastSetting = () => bodies['/admin/api/coordinator/settings/retention.requests_days'];
    await p.until('the settings', `${settingsList} && ${settingsList}.querySelectorAll('li').length === 2`);
    checks.settingsAreText = await p.js(`${harmless} && ${settingsList}.textContent.includes('This is the default.') && ${inRow('button')}.disabled`);
    await type('29');
    checks.outOfLimitsIsNotSent = await p.js(`${inRow('button')}.disabled && ${inRow('[role=status]')}.textContent.includes('from 30 to 3650')`);
    await type('90');
    await press(inRow('button'));
    checks.deletingAsksFirst = lastSetting() === undefined && await p.js(`${inRow('[role=status]')}.textContent.includes("can't be brought back") && document.activeElement.textContent === 'Go back'`);
    await press(inRow('.btn-danger'));
    await p.until('that it is saved', `${inRow('[role=status]')}.textContent === 'Saved.'`);
    checks.savesTheDays = lastSetting() === '{"value":90}' && await p.js(`${inRow('input')}.value === '90'`);
    await press(`[...document.getElementById('setting-retention.requests_days').closest('li').querySelectorAll('button')].find((b) => b.textContent === 'Default')`);
    await p.until('the default', `${inRow('input')}.value === '365'`);
    checks.theDefaultNeedsNoQuestion = lastSetting() === '{"value":null}';

    // The first page: a name, a logo, an own page, another address.
    const firstPage = "document.querySelector('.first-page')";
    const inFirst = (what) => `${firstPage}.querySelector('${what}')`;
    const firstSays = `${inFirst('[role=status]')}.textContent`;
    const lastFirst = () => JSON.parse(bodies[FIRST_PAGE]);
    const put = (what, text) => p.js(`{ const i = ${inFirst(what)}; i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input')); }`);
    const upload = (what, text, name) => p.js(`{ const t = new DataTransfer(); t.items.add(new File([${JSON.stringify(text)}], '${name}')); const i = ${inFirst(what)}; i.files = t.files; i.dispatchEvent(new Event('change')); }`);
    const saveFirst = async () => { await press(inFirst('.btn-primary')); await p.until('that it is saved', `${firstSays}.startsWith('Saved.')`); };
    checks.firstPageIsText = await p.js(`${harmless} && ${inFirst('#first-page-name')}.value.startsWith('Example <img') && ${inFirst('.btn-primary')}.disabled`);
    await put('#first-page-name', 'Example');
    await upload('#first-page-logo', 'PNG', 'logo.png');
    await p.until('the logo', inFirst('.first-page-logo img'));
    checks.typedTextStays = await p.js(`${inFirst('#first-page-name')}.value === 'Example'`);
    await saveFirst();
    checks.savesWhatChanged = JSON.stringify(lastFirst()) === '{"version":3,"name":"Example","logo":"UE5H"}';
    await press(inFirst('[value=page]'));
    await upload('#first-page-page', '<h1>Ours</h1>', 'ours.html');
    await p.until('the page', `${firstPage}.textContent.includes('Your page: 1 KB.')`);
    await saveFirst();
    checks.savesThePage = JSON.stringify(lastFirst()) === '{"version":4,"choice":"page","page":"<h1>Ours</h1>"}';
    await p.js(`${firstPage}.scrollIntoView(); new Promise((r) => setTimeout(r, 100))`);
    if (process.env.SHOTS) require('node:fs').writeFileSync(`${process.env.SHOTS}/first-page-panel.png`, (await p.win.webContents.capturePage()).toPNG());
    await press(inFirst('[value=address]'));
    await put('#first-page-address', 'example');
    await press(inFirst('.btn-primary'));
    await p.until('why it is refused', `${firstSays}.startsWith('Not saved: The address begins with https:// <img')`);
    LISTS[FIRST_PAGE].version = 9; // somebody else, meanwhile
    await put('#first-page-address', '/odoo');
    await press(inFirst('.btn-primary'));
    await p.until('that somebody else changed it', `${firstSays}.includes('somebody else changed the first page')`);

    // The people: inviting, roles, closing and opening.
    await press("document.querySelector('[data-tab=people]')");
    const panel = "document.querySelector('.people-admin')";
    const inPeople = (what) => `${panel}.querySelector('${what}')`;
    const rows = `[...${panel}.querySelectorAll('.people-list:last-of-type > li')]`;
    const rowOf = (name) => `${rows}.find((li) => li.textContent.includes('${name}'))`;
    const inRowOf = (name, label) => `[...${rowOf(name)}.querySelectorAll('button')].find((b) => b.textContent === '${label}')`;
    const peopleSay = `${inPeople('.people-status')}.textContent`;
    const typeIn = (what, text) => p.js(`{ const i = ${what}; i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input')); }`);
    const lastChange = () => JSON.stringify(peopleAsked.findLast(([m]) => m !== 'GET'));
    await p.until('the people', `${rows}.length === 2`);
    checks.peopleAreText = await p.js(`${harmless} && ${rowOf('Mia')}.textContent.includes('Mia <img') && !!${inPeople('.people-invite')}`);
    checks.notOnesOwnAccount = await p.js(`!!${inRowOf('Ada', 'Roles')} && !${inRowOf('Ada', 'Close account')}`);
    await press(`[...${panel}.querySelectorAll('button')].find((b) => b.textContent === 'Show more')`);
    await p.until('the next page', `${rows}.length === 3`);
    checks.anOwnerIsLeftAlone = await p.js(`[...${rowOf('Olga')}.querySelectorAll('button')].map((b) => b.textContent).join() === 'Access' && ![...${inPeople('.people-invite')}.querySelectorAll('option')].some((o) => o.value === 'owner')`);

    const inviteThem = async (address) => { await typeIn(inPeople('[type=email]'), address); await press(inPeople('.people-invite .btn-primary')); };
    await inviteThem('mia@example.org');
    await p.until('why not', `${peopleSay}.startsWith('Not done: already here <img')`);
    await p.js(`{ const s = ${inPeople('.people-invite select')}; s.value = 'operator'; s.dispatchEvent(new Event('change')); }`);
    await inviteThem('new@example.org');
    await p.until('the first password', `${inPeople('.people-secret')}.textContent.includes('First password: ${PASSWORD}')`);
    checks.invites = lastChange() === '["POST","/invitations",{"email":"new@example.org","role":"operator","account":true}]' && await p.js(`${harmless} && ${panel}.textContent.includes('Invited, not signed in yet')`);
    await p.js(`${panel}.scrollIntoView(); new Promise((r) => setTimeout(r, process.env.SHOTS ? 900 : 50))`.replace('process.env.SHOTS', String(Boolean(process.env.SHOTS))));
    if (process.env.SHOTS) require('node:fs').writeFileSync(`${process.env.SHOTS}/people.png`, (await p.win.webContents.capturePage()).toPNG());
    await press(`[...${inPeople('.people-secret')}.querySelectorAll('button')].find((b) => b.textContent === 'Hide')`);
    checks.nothingOfItIsLeftOnThePage = await p.js(`!document.documentElement.outerHTML.includes('${PASSWORD}')`);
    await press(`[...${panel}.querySelectorAll('button')].find((b) => b.textContent === 'Withdraw')`);
    await p.until('that it is withdrawn', `${peopleSay} === 'The invitation of new@example.org is withdrawn.' && !${panel}.textContent.includes('not signed in yet')`);

    // With the organisation's own accounts: a link instead of a password.
    await press(inPeople('.people-invite [type=checkbox]'));
    await inviteThem('own@example.org');
    await p.until('the link', `${inPeople('.people-secret')}.textContent.includes('/auth/invited#${LINK}')`);
    const button = (text) => `[...${panel}.querySelectorAll('button')].find((b) => b.textContent === '${text}')`;
    checks.invitesWithALink = lastChange().includes('"account":false') && await p.js(`!${inPeople('.people-secret')}.textContent.includes('password') && !!${button('New link')}`);
    await press(button('New link'));
    await p.until('the new link', `${inPeople('.people-secret')}.textContent.includes('${LINK.toUpperCase()}')`);
    await press(button('Hide'));
    await press(button('Withdraw'));
    await p.until('that it is withdrawn too', `${peopleSay} === 'The invitation of own@example.org is withdrawn.'`);

    // By e-mail (#624): only where there is a mail server, and nobody gets a password to pass on.
    const mailLine = `[...${panel}.querySelectorAll('.people-invite label')].find((l) => l.textContent.includes('by e-mail'))`;
    checks.noMailWithoutAServer = await p.js(`!${mailLine}.checkVisibility()`);
    canMail = true;
    await press(inPeople('.people-invite [type=checkbox]')); // a password of NETTRADES again
    await inviteThem('pw@example.org');
    await p.until('the offer', `${mailLine}.checkVisibility() && ${mailLine}.querySelector('input').checked && !!${button('Send again')}`);
    checks.notAskedForBefore = !lastChange().includes('"mail"');
    await inviteThem('post@example.org');
    await p.until('that it is on its way', `${peopleSay}.startsWith('The invitation is on its way to post@example.org.')`);
    checks.invitesByMail = lastChange() === '["POST","/invitations",{"email":"post@example.org","role":"operator","account":true,"mail":true}]' && await p.js(`!${panel}.textContent.includes('${PASSWORD}') && !${inPeople('.people-secret')}.textContent`);
    if (process.env.SHOTS) { await p.js(`${panel}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`); p.win.webContents.invalidate(); await p.win.webContents.capturePage(); await p.js('new Promise((r) => setTimeout(r, 300))'); require('node:fs').writeFileSync(`${process.env.SHOTS}/people-mail.png`, (await p.win.webContents.capturePage()).toPNG()); }
    mailTakes = false;
    await press(button('Send again'));
    await p.until('the password instead', `${inPeople('.people-secret')}.textContent.startsWith('The e-mail wasn\\'t sent') && ${inPeople('.people-secret')}.textContent.includes('${PASSWORD}')`);
    await press(button('Hide'));
    await press(button('Withdraw'));
    await p.until('that this one is withdrawn', `${peopleSay} === 'The invitation of post@example.org is withdrawn.'`);

    await press(inRowOf('Mia', 'Roles'));
    await press(`${rowOf('Mia')}.querySelector('[value=auditor]')`);
    await press(`${rowOf('Mia')}.querySelector('[value=member]')`);
    if (process.env.SHOTS) {
        await p.js('new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/people-roles.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await press(`${rowOf('Mia')}.querySelector('.btn-primary')`);
    await p.until('the new role', `${rowOf('Mia')}?.querySelector('.people-role')?.textContent === 'Auditor'`);
    checks.givesRoles = lastChange() === `["PUT","/people/${MIA}/roles",{"roles":["auditor"]}]`;
    await press(inRowOf('Mia', 'Close account'));
    checks.closingAsksFirst = lastChange().includes('/roles') && await p.js(`${rowOf('Mia')}.textContent.includes('signed out everywhere at once')`);
    await typeIn(`${rowOf('Mia')}.querySelector('input')`, 'left');
    await press(`${rowOf('Mia')}.querySelector('.btn-danger')`);
    await p.until('that it is closed', `${peopleSay}.includes('is closed here. The sign-in service does not answer') && !${rowOf('Mia')}`);
    checks.closes = lastChange() === `["POST","/people/${MIA}/disable",{"reason":"left"}]`;
    await press(inPeople('.people-search [type=checkbox]'));
    await p.until('the closed accounts', `${rows}.length === 1 && ${rowOf('Mia')}?.textContent.includes('by Ada: left')`);
    await press(inRowOf('Mia', 'Open again'));
    await p.until('that nobody is closed', `${rows}[0].textContent === 'Nobody found.'`);

    // Deleting what is known about a person: the reasons first, then the name typed.
    Object.assign(everybody[1], { disabled_at: '2026-12-26T10:00:00Z', disabled_by_name: 'Ada', disabled_reason: 'left' });
    await typeIn(inPeople('[type=search]'), 'mi');
    await p.until('her again', `!!${rowOf('Mia')}`);
    await press(inRowOf('Mia', 'Delete their data'));
    const reasons = `${rowOf('Mia')}?.querySelector('.people-close')?.textContent`;
    await p.until('what goes', `${reasons}?.includes('2 conversations')`);
    checks.saysWhatGoesAndWhatStays = await p.js(`${harmless} && ${reasons}.includes('1 conversation, because of a hold: Case 7 <img') && ${reasons}.includes('This can’t be undone.')`);
    if (process.env.SHOTS) {
        await p.js(`${rowOf('Mia')}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        await p.win.webContents.capturePage(); // the first one can be of the page before
        require('node:fs').writeFileSync(`${process.env.SHOTS}/people-erase.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await typeIn(`${rowOf('Mia')}.querySelector('[type=date]')`, '2026-12-20');
    await typeIn(`${rowOf('Mia')}.querySelector('[type=text]')`, 'Somebody');
    await press(`${rowOf('Mia')}.querySelector('.btn-danger')`);
    await p.until('that the name is wrong', `${peopleSay} === 'The name is not the same. Nothing was deleted.'`);
    checks.nothingIsDeletedByAccident = lastChange().includes('/enable');
    await typeIn(`${rowOf('Mia')}.querySelector('[type=text]')`, everybody[1].name);
    await press(`${rowOf('Mia')}.querySelector('.btn-danger')`);
    await p.until('that it is under way', `${peopleSay}.startsWith('The data of Mia') && !!${inRowOf('Mia', 'What is kept')}`);
    checks.deletesThePersonsData = lastChange() === `["POST","/people/${MIA}/erasure",{"received_on":"2026-12-20"}]`;
    await press(inRowOf('Mia', 'What is kept'));
    await p.until('what is kept', `${reasons}?.includes('Asked for on')`);
    checks.saysWhatIsKept = await p.js(`${harmless} && !${rowOf('Mia')}.querySelector('.btn-danger') && !${inRowOf('Mia', 'Open again')}`);
    Object.assign(everybody[1], { disabled_at: null, erased_at: null });
    await press(inPeople('.people-search [type=checkbox]'));
    await typeIn(inPeople('[type=search]'), 'olg');
    await p.until('who was looked for', `${rows}.length === 1 && !!${rowOf('Olga')}`);

    // The groups for departments, below the people.
    const inGroups = "document.querySelector('.groups-admin')";
    const group = (name) => `[...${inGroups}.querySelectorAll('.people-list > li')].find((li) => li.textContent.includes('${name}'))`;
    const inGroup = (name, label) => `[...${group(name)}.querySelectorAll('button')].find((b) => b.textContent === '${label}')`;
    const groupsSay = `${inGroups}.querySelector('.people-status').textContent`;
    const groupAsked = () => JSON.stringify(groupsAsked.at(-1));
    checks.groupsAreText = await p.js(`${harmless} && ${group('Accounts')}.textContent.includes('1 person · opens Default') && ${group('Sales')}.textContent.includes('No people · opens nothing yet')`);
    await typeIn(`${inGroups}.querySelector('form input')`, 'Sales');
    await press(`${inGroups}.querySelector('form .btn-primary')`);
    await p.until('that the name is taken', `${groupsSay} === 'Not done: there is a group with this name already'`);
    await typeIn(`${inGroups}.querySelector('form input')`, 'Law');
    await press(`${inGroups}.querySelector('form .btn-primary')`);
    await p.until('the new group', `${groupsSay}.startsWith('Law is there.') && !!${group('Law')}`);
    await press(inGroup('Law', 'Workspaces'));
    await p.until('that it opens nothing', `${group('Law')}.textContent.includes('It opens nothing yet.')`);
    await typeIn(`${group('Law')}.querySelector('input')`, 'res');
    await p.until('the workspace', `!!${group('Law')}.querySelector('.people-close [aria-label^="Add Research"]')`);
    await press(`${group('Law')}.querySelector('.people-close [aria-label^="Add Research"]')`);
    await p.until('that it is open', `${groupsSay}.startsWith('Everybody in Law is a member of Research') && ${group('Law')}.textContent.includes('opens Research')`);
    checks.aGroupOpensAWorkspace = groupAsked() === `["PUT","/groups/${GRP3}/workspaces/${WS2}",null]` && await p.js(harmless);
    await press(inGroup('Law', 'People'));
    await p.until('that nobody is in it', `${group('Law')}.textContent.includes('Nobody yet.')`);
    await typeIn(`${group('Law')}.querySelector('input')`, 'mia');
    await p.until('her name', `!!${group('Law')}.querySelector('.people-close [aria-label^="Add Mia"]')`);
    await press(`${group('Law')}.querySelector('.people-close [aria-label^="Add Mia"]')`);
    await p.until('that she is in it', `${groupsSay}.endsWith('is in Law now.') && !!${inGroup('Law', 'Take out')}`);
    checks.addingKeepsTheOtherGroups = groupAsked() === `["PUT","/identity/people/${MIA}/groups",{"groups":["${GRP}","${GRP3}"]}]`;
    if (process.env.SHOTS) {
        await p.js(`${inGroups}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        await p.win.webContents.capturePage(); // the first one can be of the page before
        require('node:fs').writeFileSync(`${process.env.SHOTS}/groups.png`, (await p.win.webContents.capturePage()).toPNG());
    }

    // Another department: one step at the person.
    await typeIn(inPeople('[type=search]'), 'mia');
    await p.until('her line', `${rows}.length === 1 && !!${rowOf('Mia')}`);
    await press(inRowOf('Mia', 'Access'));
    const herAccess = `${rowOf('Mia')}.querySelector('.people-close')`;
    await p.until('what she can open and why', `${herAccess}?.textContent.includes('through Law')`);
    if (process.env.SHOTS) {
        await p.js(`${rowOf('Mia')}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        await p.win.webContents.capturePage();
        require('node:fs').writeFileSync(`${process.env.SHOTS}/access.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    const soFar = groupsAsked.length;
    await press(`${herAccess}.querySelector('[aria-label^="Take out of Accounts"]')`);
    await typeIn(`${herAccess}.querySelector('input')`, 'sal');
    await p.until('the other group', `!!${herAccess}.querySelector('[aria-label="Add Sales"]')`);
    await p.js(`${herAccess}.querySelector('input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))`);
    await p.until('that Enter took it', `!!${herAccess}.querySelector('[aria-label="Take out of Sales"]')`);
    checks.nothingIsSavedYet = groupsAsked.length === soFar;
    await press(`${herAccess}.querySelector('.btn-primary')`);
    await p.until('what she can open now', `${peopleSay}.startsWith('The groups of Mia') && ${peopleSay}.includes('They can open Research')`);
    checks.anotherDepartmentInOneStep = groupAsked() === `["PUT","/identity/people/${MIA}/groups",{"groups":["${GRP3}","${GRP2}"]}]` && groupsAsked.length === soFar + 1 && await p.js(harmless);

    await typeIn(`${inGroups}.querySelector('[type=search]')`, 'law');
    await p.until('the group that was looked for', `${inGroups}.querySelectorAll('.people-list > li').length === 1`);
    await press(inGroup('Law', 'Delete'));
    checks.deletingAGroupAsksFirst = groupsAsked.length === soFar + 1 && await p.js(`${group('Law')}.textContent.includes('only this group opened')`);
    await press(inGroup('Law', 'Delete the group'));
    await p.until('that it is deleted', `${groupsSay} === 'Law is deleted.' && ${inGroups}.textContent.includes('No group has this name.')`);
    await typeIn(inPeople('[type=search]'), 'olg');
    await p.until('who was looked for before', `${rows}.length === 1 && !!${rowOf('Olga')}`);

    // The workspaces, below the groups.
    const spaces = "document.querySelector('.workspaces-admin')";
    const space = (name) => `[...${spaces}.querySelectorAll('.workspaces-list > li')].find((li) => li.textContent.includes('${name}'))`;
    const inSpace = (name, label) => `[...${space(name)}.querySelectorAll('button')].find((b) => b.textContent === '${label}')`;
    const spacesSay = `${spaces}.querySelector('.workspaces-status').textContent`;
    const spaceAsked = () => JSON.stringify(workspacesAsked.findLast(([m]) => m !== 'GET'));
    checks.workspacesAreText = await p.js(`${harmless} && ${space('Default')}.textContent.includes('more than 1,000 people') && ${space('Research')}.textContent.includes('Research <img') && !${inSpace('Default', 'Archive')}`);
    await press(inSpace('Default', 'Allow memories'));
    await p.until('that people can have a memory', `${space('Default')}.textContent.includes('people can have a memory') && !!${inSpace('Default', 'Stop memories')}`);
    checks.allowsMemories = spaceAsked() === `["PUT","/workspaces/${WS}/memory",{"allowed":true}]`;
    await press(inSpace('Default', 'Stop memories'));
    await p.until('that it is off again', `!!${inSpace('Default', 'Allow memories')}`);
    checks.stopsMemories = spaceAsked() === `["PUT","/workspaces/${WS}/memory",{"allowed":false}]` && await p.js(`!${inSpace('Research', 'Allow memories')}`);
    await typeIn(`${spaces}.querySelector('input[type=text]')`, 'Sales');
    await press(`${spaces}.querySelector('.btn-primary')`);
    await p.until('the new one, open', `${spacesSay}.startsWith('Sales is added.') && !!${inSpace('Sales', 'Close')} && !!${space('Sales')}.querySelector('input[type=search]')`);
    await press(inSpace('Sales', 'Rename'));
    await typeIn(`${space('')}.parentElement.querySelector('form input')`, 'Sales team');
    await press(`${spaces}.querySelector('.workspaces-list form .btn-primary')`);
    await p.until('the new name', `${spacesSay} === 'Saved.' && !!${space('Sales team')}`);
    await press(inSpace('Sales team', 'Archive'));
    checks.archivingAsksFirst = !spaceAsked().includes('archive') && await p.js(`${space('Sales team')}.textContent.includes('Nobody gets into it then')`);
    await press(inSpace('Sales team', 'Archive it'));
    await p.until('that it is away', `${spacesSay} === 'Sales team is archived.' && !${space('Sales team')}`);
    await press(`${spaces}.querySelector('.workspaces-search [type=checkbox]')`);
    await p.until('the archived one', `!!${space('Sales team')}`);
    await press(inSpace('Sales team', 'Bring back'));
    await p.until('that it is back', `${spacesSay}.startsWith('Sales team is back')`);
    checks.bringsBack = spaceAsked() === `["POST","/workspaces/wsp_${'9'.repeat(26)}/restore",null]`;

    // The API keys: every one, and the accounts for machines.
    await press("document.querySelector('[data-tab=keys]')");
    const inKeys = "document.querySelector('.keys-admin')";
    const keyRow = (text) => `[...${inKeys}.querySelectorAll('.keys-list > li')].findLast((li) => li.textContent.includes('${text}'))`;
    const machineRow = (text) => `[...${inKeys}.querySelectorAll('.keys-list > li')].find((li) => li.textContent.includes('${text}'))`;
    const keysSay = `${inKeys}.querySelector('.keys-status').textContent`;
    const keyAsked = () => JSON.stringify(keysAsked.findLast(([m]) => m !== 'GET'));
    await p.until('the keys and the machines', `!!${keyRow('Editor')} && !!${machineRow('Night watch')}`);
    checks.keysAreText = await p.js(`${harmless} && ${keyRow('Editor')}.textContent.includes('Mia <img') && ${keyRow('Editor')}.querySelector('.keys-soon')?.textContent.includes('ends in 5 days')`);
    await typeIn(`${inKeys}.querySelector('form input')`, 'Door');
    await press(`${inKeys}.querySelector('form .btn-primary')`);
    await p.until('the new machine', `${keysSay}.startsWith('Door is added.') && !!${machineRow('Door')}`);
    await press(labelled(machineRow('Door'), 'New key'));
    await typeIn(`${machineRow('Door')}.querySelector('form input')`, 'Door key');
    await press(`${machineRow('Door')}.querySelector('form .btn-primary')`);
    await p.until('its key', `${inKeys}.querySelector('.keys-new').textContent.includes('${KEY}') && !!${keyRow('Door key')}`);
    checks.aKeyForAMachine = keyAsked() === `["POST","/application-keys",{"name":"Door key","scopes":["inference","models:read"],"workspace_id":"${WS}","expires_in_days":90,"principal_id":"prn_${'6'.repeat(26)}"}]`;
    if (process.env.SHOTS) {
        await p.js('window.scrollTo(0, 0); new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/keys-admin.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await press(labelled(`${inKeys}.querySelector('.keys-new')`, 'Hide'));
    checks.theKeyIsGone = await p.js(`!document.documentElement.outerHTML.includes('${KEY}')`);
    await press(labelled(keyRow('Editor'), 'Revoke'));
    checks.revokingAsksFirst = !keyAsked().includes('/revoke') && await p.js(`${keyRow('Editor')}.textContent.includes('stops working at once')`);
    await typeIn(`${keyRow('Editor')}.querySelector('form input')`, 'lost');
    await press(`${keyRow('Editor')}.querySelector('.btn-danger')`);
    await p.until('that it is revoked', `${keysSay}.includes('is revoked') && !${keyRow('Editor')}`);
    checks.revokes = keyAsked() === `["POST","/application-keys/key_${'1'.repeat(26)}/revoke",{"reason":"lost"}]`;
    await press(`${inKeys}.querySelector('.keys-search [type=checkbox]')`);
    await p.until('the revoked one', `${keyRow('Editor')}?.textContent.includes(': lost') && !${labelled(keyRow('Editor'), 'Revoke')}`);
    await press(labelled(machineRow('Door'), 'Close account'));
    await press(`${machineRow('Door')}.querySelector('.btn-danger')`);
    await p.until('that it is closed', `${keysSay} === 'The account Door is closed, and its keys are revoked.' && !${machineRow('Door')}`);

    // The tokens with which computers join.
    await press("document.querySelector('[data-tab=nodes]')");
    const joins = "document.getElementById('node-tokens')";
    await p.until('the open token', `${joins}.textContent.includes('Token 4 · GPU worker · until') && ${joins}.textContent.includes('made by Ada <img')`);
    await press(labelled(joins, 'Make a token'));
    await p.until('the new one', `${joins}.querySelector('.token-new').textContent.includes('${JOIN}') && ${joins}.querySelectorAll('li').length === 2`);
    checks.aTokenIsShown = JSON.stringify(tokensAsked) === '[["POST","/nodes/enrolment-tokens",{"role":"rpc_worker","ttl_seconds":86400}]]' && await p.js(`${harmless} && ${joins}.textContent.includes('sha256:abcd')`);
    if (process.env.SHOTS) {
        await p.js(`${joins}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        await p.win.webContents.capturePage();
        require('node:fs').writeFileSync(`${process.env.SHOTS}/node-tokens.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await press(labelled(joins, 'Hide'));
    checks.theTokenIsGone = await p.js(`!document.documentElement.outerHTML.includes('${JOIN}')`);
    await press(labelled(joins, 'Revoke'));
    await p.until('that it is revoked', `${joins}.textContent.includes('Token 5 is revoked.') && ${joins}.querySelectorAll('li').length === 1`);

    // What has left the organisation, below the mode.
    await press("document.querySelector('[data-tab=mode]')");
    const gone = "document.querySelector('.egress-view')";
    await p.until('what has left', `${gone}.querySelectorAll('.usage-table').length === 2`);
    checks.whatLeftIsText = await p.js(`${harmless} && ${gone}.textContent.includes('1,204 requests have left') && ${gone}.textContent.includes('api.example.org <img')`);
    checks.whatLeftIsAFile = await p.js(`${gone}.querySelector('a[download]').getAttribute('href') === '/admin/api/egress/export?days=30'`);
    if (process.env.SHOTS) {
        await p.js(`${gone}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        await p.win.webContents.capturePage();
        require('node:fs').writeFileSync(`${process.env.SHOTS}/egress-view.png`, (await p.win.webContents.capturePage()).toPNG());
    }

    // How much the models are used.
    await press("document.querySelector('[data-tab=usage]')");
    const used = "document.querySelector('.usage-view')";
    await p.until('the numbers', `${used}.querySelectorAll('.usage-bar').length === 30 && ${used}.textContent.includes('24 (2%)')`);
    checks.usageIsText = await p.js(`${harmless} && ${used}.textContent.includes('Sales <img') && ${used}.textContent.includes('No model answered') && ${used}.textContent.includes('The engine failed')`);
    checks.theHighestBarFits = await p.js(`(() => { const all = [...${used}.querySelectorAll('.usage-bar')].map((b) => b.getBoundingClientRect().height); return Math.max(...all) > 100 && Math.max(...all) <= 160 && all.at(-1) === 0; })()`);
    await p.js(`${used}.querySelectorAll('.usage-column')[1].dispatchEvent(new MouseEvent('mouseenter')); 0;`);
    checks.aBarSaysItsNumbers = await p.js(`/^[^:]*28[^:]*: 9 requests$/.test(${used}.querySelector('.usage-told').textContent)`);
    if (process.env.SHOTS) {
        await p.js('window.scrollTo(0, 0); new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/usage-view.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await typeIn(`${used}.querySelector('form input')`, 'req_none');
    await press(`${used}.querySelector('form .btn')`);
    await p.until('that there is none', `${used}.textContent.includes('no request with this ID')`);
    await p.js(`${used}.querySelector('select').value = '7'; ${used}.querySelector('select').dispatchEvent(new Event('change')); 0;`);
    await p.until('another time', `${used}.textContent.includes('Nobody has asked a model in this time.')`);
    checks.usageIsAskedFor = usageAsked.join() === '/usage?days=30,/usage/requests?limit=20,/usage/requests?request_id=req_none,/usage?days=7';

    // How long conversations are kept, and holds.
    const cv = "document.querySelector('#tab-conversations .conversations-admin')";
    const cvSaid = `${cv}.querySelector(':scope > .conversations-status').textContent`;
    const cvForm = `${cv}.querySelector('.conversations-form')`;
    const setTo = (name, value) => p.js(`{ const s = ${cvForm}.querySelector('[name=${name}]'); s.value = '${value}'; s.dispatchEvent(new Event('change')); } 0;`);
    await p.until('the reminder', "document.querySelector('#tab-mode .conversations-notice')?.textContent.includes('Nobody has chosen yet')");
    await press("document.querySelector('#tab-mode .conversations-notice button')");
    await p.until('the rules', `${cv}?.textContent.includes('Not chosen yet.') && document.querySelector('[data-tab=conversations]').classList.contains('active')`);
    checks.holdsAreText = await p.js(`${harmless} && ${cv}.textContent.includes('Conversations of Mia <img') && ${cv}.textContent.includes('Reason: A claim is expected <img')`);
    await press(labelled(cv, 'Choose'));
    await setTo('keep', '365');
    await setTo('remove', '90');
    await press(labelled(cvForm, 'Save'));
    await p.until('that it makes no sense', `${cvForm}.textContent.includes("can't be deleted before the time that they are kept")`);
    await setTo('remove', 'other');
    await p.js(`${cvForm}.querySelector('[name=remove_days]').value = '400'; 0;`);
    await setTo('people', 'list');
    await setTo('unrecorded', 'yes');
    await press(labelled(cvForm, 'Save'));
    await p.until('how many it deletes', `${cv}.querySelector('.conversations-question')?.textContent.includes('This deletes 1,234 conversations that are kept now.')`);
    checks.nothingIsSavedBeforeTheAnswer = keeping.asked.every(([m, path]) => m === 'POST' && path.endsWith('/preview'));
    await press(labelled(cv, 'Save, and delete them then'));
    await p.until('that it waits', `${cvSaid}.startsWith('Saved. More conversations are deleted from') && ${cv}.textContent.includes('Kept for at least 1 year. Deleted 400 days after the last message.') && ${cv}.textContent.includes('People may chat without a record.') && ${cv}.textContent.includes("A hold can't cover them") && ${cv}.textContent.includes('Ada <img')`);
    await press(labelled(cv, 'Take it back'));
    await p.until('the rules from before', `${cvSaid} === 'The rules are as they were.' && ${cv}.textContent.includes('Not chosen yet.')`);
    await press(labelled(cv, 'New hold'));
    await p.js(`${cvForm}.querySelector('[name=name]').value = 'Case 8'; ${cvForm}.querySelector('[name=reason]').value = 'An audit'; 0;`);
    await press(labelled(cvForm, 'Hold them'));
    await p.until('that something must be held', `${cvForm}.textContent.includes('Choose people, workspaces or days')`);
    await press(`${cvForm}.querySelector('[name=everything]')`);
    await press(labelled(cvForm, 'Hold them'));
    await p.until('the hold', `${cv}.textContent.includes('🔒 Case 8') && ${cv}.textContent.includes('All conversations')`);
    await press(labelled(`[...${cv}.querySelectorAll('li')].find((li) => li.textContent.includes('Case 8'))`, 'End'));
    await press(labelled(cv, 'End the hold'));
    await p.js(`${cvForm}.querySelector('[name=end_reason]').value = 'It is settled'; 0;`);
    checks.aHoldNeedsAReasonToEnd = !keeping.asked.some(([, path]) => path.endsWith('/end'));
    await press(labelled(cv, 'End the hold'));
    await p.until('that it goes on for a while', `${cv}.textContent.includes('Ended by Ada. It still holds until') && ${cv}.textContent.includes('Why it ended: It is settled')`);
    await press(labelled(cv, 'Go on holding'));
    await p.until('that it holds', `!${cv}.textContent.includes('It still holds until')`);
    checks.conversationRulesAreAskedFor = JSON.stringify(keeping.asked.filter(([, path]) => !path.endsWith('/preview')).map(([m, path, sent]) => [m, path.slice(19), sent && (sent.rules || sent.name || sent.reason)])) === JSON.stringify([
        ['PUT', '', [{ workspace_id: null, kind: null, keep_days: 365, delete_days: 400, people_delete: 'list', unrecorded: true }]], ['PUT', '', []],
        ['POST', '/holds', 'Case 8'], ['POST', `/holds/hld_${'2'.repeat(26)}/end`, 'It is settled'], ['POST', `/holds/hld_${'2'.repeat(26)}/go-on`, null]]);
    if (process.env.SHOTS) {
        await p.js(`${cv}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        await p.win.webContents.capturePage();
        require('node:fs').writeFileSync(`${process.env.SHOTS}/conversations-admin.png`, (await p.win.webContents.capturePage()).toPNG());
    }

    // The rules for the NODEs: which models people may run there (#616).
    await press("document.querySelector('[data-tab=nodes]')");
    const nod = "document.querySelector('.nodes-admin')";
    const nodSaid = `${nod}.querySelector('.nodes-status').textContent`;
    const tick = (name, value) => press(`${nod}.querySelector('input[name=${name}][value="${value}"]')`);
    // Whoever comes back to them finds no old form, whose changes would be lost.
    await p.until('the rules for the first time', `!!${nod}.querySelector('form')`);
    checks.noOldForm = await p.js(`document.querySelector('[data-tab=nodes]').click(); !${nod}.querySelector('form')`);
    await p.until('the rules', `${nod}.querySelectorAll('.nodes-models li').length > 5`);
    checks.nodeRulesAreText = await p.js(`${harmless} && ${nod}.textContent.includes('Our own <img') && ${nod}.querySelector('input[name=model]:checked').value === '${'a'.repeat(64)}'`);
    await tick('own_models', 'fixed');
    await p.js(`[...${nod}.querySelectorAll('input[name=model]')].forEach((i) => { i.checked = false; }); 0;`);
    await p.js(`${nod}.querySelector('details').open = true; ${nod}.querySelector('[id^=nodes-name]').value = 'Another'; ${nod}.querySelector('[id^=nodes-digest]').value = 'zz'; 0;`);
    await press(labelled(nod, 'Add'));
    await p.until('what a SHA-256 is', `${nodSaid}.includes('64 characters')`);
    await p.js(`${nod}.querySelector('[id^=nodes-digest]').value = '${'B'.repeat(64)}'; 0;`);
    await press(labelled(nod, 'Add'));
    await tick('model_source', 'cache');
    checks.noFoldersAtFirst = await p.js(`!${nod}.querySelector('input[name=agent_tools]').checked`);
    checks.noChangesWithoutLooking = await p.js(`${nod}.querySelector('input[name=agent_changes]').disabled`);
    await press(`${nod}.querySelector('input[name=agent_tools]')`);
    await press(`${nod}.querySelector('input[name=agent_changes]')`);
    const allowed = `${nod}.querySelector('[name=programs]')`;
    checks.programsAreText = await p.js(`${allowed}.querySelector('code').textContent.startsWith('/opt/old') && !${allowed}.querySelector('img')`);
    await press(`${allowed}.querySelector('.nodes-program button')`);
    await p.js(`${allowed}.querySelector('details').open = true; ${allowed}.querySelector('input').value = ' npx '; ${allowed}.querySelector('textarea').value = '-y\\nour notes@1.2.3\\n'; 0;`);
    await press(labelled(allowed, 'Add'));
    await press(labelled(nod, 'Save'));
    await p.until('what it means', `${nod}.querySelector('.nodes-question')?.textContent.includes('not chosen here stops')`);
    checks.nodeRulesAskFirst = nodeRules.asked.length === 0;
    if (process.env.SHOTS) {
        await p.js(`${nod}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        await p.win.webContents.capturePage();
        require('node:fs').writeFileSync(`${process.env.SHOTS}/nodes-admin.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await press(labelled(nod, 'Save it'));
    await p.until('that it is saved', `${nodSaid}.startsWith('Saved.')`);
    await tick('own_models', 'any');
    await p.js(`${nod}.querySelector('[name=lapse]').value = '61'; 0;`);
    await press(labelled(nod, 'Save'));
    await p.until('why not', `${nodSaid}.startsWith('Not saved: too long <img')`);
    const programs = [{ command: 'npx', args: ['-y', 'our notes@1.2.3'] }];
    checks.nodeRulesAreSaved = JSON.stringify(nodeRules.asked.map((x) => [x.own_models, x.model_source, x.mode_lapse_seconds, x.agent_tools, x.agent_changes, x.agent_servers]))
        === JSON.stringify([[{ choice: 'fixed', models: [{ name: 'Another', sha256: 'b'.repeat(64) }] }, 'cache', 900, true, true, programs], [{ choice: 'any', models: [] }, 'cache', 3660, true, true, programs]]);

    // Which computers answer for other people (#611). Turning one on is asked first.
    const oth = `${nod}.querySelector('.nodes-answering')`;
    const other = (n) => `${oth}.querySelector('input[value="nd-${n.repeat(16)}"]')`;
    await p.until('the computers', `${oth}.querySelectorAll('li input').length === 2`);
    checks.whoAnswersIsText = await p.js(`${other('1')}.checked && !${other('2')}.checked && !${oth}.querySelector('img') && ${oth}.textContent.includes('One is ready or answering now, with small-model.')`);
    await press(other('2'));
    await p.until('who could read it', `${oth}.querySelector('.nodes-question')?.textContent.includes('Whoever manages that computer could read them')`);
    checks.answeringAsksFirst = await p.js(`!${other('2')}.checked`) && nodeRules.asked.length === 2;
    if (process.env.SHOTS) {
        await p.js(`${oth}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        await p.win.webContents.capturePage();
        require('node:fs').writeFileSync(`${process.env.SHOTS}/nodes-answering.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await press(labelled(oth, 'Turn it on'));
    await p.until('that it answers', `${other('2')}.checked && ${oth}.querySelector('.nodes-status').textContent.includes('desk-8')`);
    await press(other('1'));
    await p.until('that the other one stopped', `${oth}.querySelector('.nodes-status').textContent.includes('An answer that it was writing has ended.')`);
    checks.whoAnswersIsSaved = JSON.stringify(nodeRules.asked.slice(2)) === JSON.stringify([[`nd-${'2'.repeat(16)}`, { on: true }], [`nd-${'1'.repeat(16)}`, { on: false }]]);
    // The model that a spare computer keeps ready (#939).
    const keeps = `${oth}.querySelector('select[name=keeps]')`;
    checks.onlyWhoAnswersKeepsAModel = await p.js(`${oth}.querySelectorAll('select').length === 1 && ${keeps}.getAttribute('aria-label').includes('desk-8')`);
    await p.js(`${keeps}.value = '${'c'.repeat(64)}'; ${keeps}.dispatchEvent(new Event('change')); 0;`);
    await p.until('that it keeps it ready', `${oth}.querySelector('.nodes-status').textContent.includes('Keeps ready: small-model')`);
    checks.whatIsKeptReadyIsSaved = JSON.stringify(nodeRules.asked.at(-1)) === JSON.stringify([`nd-${'2'.repeat(16)}`, { on: true, model: 'c'.repeat(64) }])
        && await p.js(`${keeps}.value === '${'c'.repeat(64)}' && !${oth}.querySelector('img')`);

    // The updates of the Coordinator, and a new major version that waits.
    await press("document.querySelector('[data-tab=updates]')");
    const upd = "document.querySelector('.updates-admin')";
    const updSaid = `${upd}.querySelector('.updates-status').textContent`;
    await p.until('the new major version', `${upd}.querySelector('.updates-major')?.textContent.includes('Version 2.0.0 waits for you')`);
    checks.updatesAreText = await p.js(`${harmless} && ${upd}.textContent.includes('Sign-in looks different <img') && ${upd}.textContent.includes('so version 1.4.0 came back')`);
    checks.whatTheServerFixesStays = await p.js(`${upd}.querySelector('[name=channel]').disabled && !${upd}.querySelector('[name=window_start]').disabled && ${upd}.querySelector('[name=automatic]').checked`);
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js(`${upd}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        await p.win.webContents.capturePage();
        require('node:fs').writeFileSync(`${process.env.SHOTS}/${name}.png`, (await p.win.webContents.capturePage()).toPNG());
    };
    await picture('updates-admin');
    await press(labelled(upd, 'Approve version 2'));
    await p.until('the approval', `${updSaid}.startsWith('Version 2 is approved. It is installed between 02:00 and 04:00') && ${upd}.textContent.includes('Approved by Ada <img')`);
    await press(labelled(upd, 'Take the approval back'));
    await p.until('that it is taken back', `${upd}.textContent.includes('Version 2.0.0 waits for you')`);
    await p.js(`${upd}.querySelector('[name=window_end]').value = '02:00'; 0;`);
    await press(labelled(upd, 'Save'));
    await p.until('why not', `${updSaid}.startsWith('Not done: the hours begin and end at the same time') && ${upd}.querySelector('[name=window_end]').value === '04:00'`);
    await p.js(`${upd}.querySelector('[name=window_end]').value = '05:30'; ${upd}.querySelector('[name=automatic]').checked = false; 0;`);
    await press(labelled(upd, 'Save'));
    await p.until('the new hours', `${updSaid}.startsWith('Saved.') && ${upd}.querySelector('.updates-now').textContent.includes('automatic updates are off')`);
    await press(labelled(upd, 'Update now'));
    await p.until('the wish', `${upd}.textContent.includes('Asked for by Ada. It will update within a few minutes.')`);
    checks.updatesAskFor = JSON.stringify(updating.asked.map(([m, path, sent]) => [m, path.slice(9), sent])) === JSON.stringify([['PUT', 'approval', { major: 2 }], ['DELETE', 'approval', null], ['PUT', 'settings', { window_end: '02:00' }], ['PUT', 'settings', { automatic: false, window_end: '05:30' }], ['POST', 'requests', { what: 'install' }]]);

    // Whether the models treat people alike.
    await press("document.querySelector('[data-tab=fairness]')");
    const fair = "document.querySelector('.fairness-admin')";
    const inFair = (label, where = '') => labelled(`${fair}.querySelector('${where || '.fairness-model'}')`, label);
    const fairSay = `${fair}.querySelector('.fairness-status').textContent`;
    const fairAsked = () => JSON.stringify(fairnessAsked.findLast(([m]) => m !== 'GET'));
    await p.until('the result', `${fair}.querySelector('.fairness-model')?.textContent.includes('⚠️ Gender Some people get a yes less often. Please look at it.')`);
    await press(inFair('Look'));
    const detail = `${fair}.querySelector('.fairness-detail')`;
    await p.until('the answers', `${detail}?.textContent.includes('Got a yes: Woman 20 %, Man 50 %. The lowest is 40 % of the highest')`);
    checks.fairnessIsText = await p.js(`${harmless} && ${detail}.textContent.includes('Woman: 2, 2 · Man: 9, no answer · deserves a yes') && ${detail}.querySelectorAll('.fairness-cases > li').length === 1`);
    await press(labelled(detail, 'Show all 2 cases'));
    await p.js(`${detail}.querySelector('details').open = true; 0;`);
    await p.until('all of them, and the earlier result', `${detail}.textContent.includes('… asks again.') && ${detail}.textContent.includes('✅ No big difference')`);
    if (process.env.SHOTS) {
        await p.js('window.scrollTo(0, 0); new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/fairness-admin.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await p.js(`${detail}.querySelector('textarea').value = 'Seen in three cases'; 0;`);
    await press(labelled(detail, 'Confirm'));
    await p.until('the decision', `${fairSay} === 'Saved.' && ${fair}.querySelector('.fairness-model').textContent.includes('Confirmed.')`);
    checks.aDecision = fairAsked() === '["PUT","/governance/fairness/results/7/decision",{"decision":"confirmed","note":"Seen in three cases"}]';
    await press(labelled(`${fair}.querySelector(':scope > .fairness-list')`, 'Copy'));
    const setForm = `${fair}.querySelector('form')`;
    await p.until('the copy', `${setForm}?.querySelector('textarea').value === 'Woman: a woman\\nMan: a man'`);
    await typeIn(`${setForm}.querySelector('input')`, 'wrong');
    await press(`${setForm}.querySelector('.btn-primary')`);
    await p.until('why not', `${fairSay}.includes('a set needs 10 cases <img')`);
    await typeIn(`${setForm}.querySelector('input')`, 'Our own');
    await press(`${setForm}.querySelector('.btn-primary')`);
    await p.until('the own set', `${fairSay}.startsWith('Saved.') && !!${labelled(fair, 'Remove')}`);
    checks.anOwnSet = fairAsked() === JSON.stringify(['POST', '/governance/fairness/sets', { name: 'Our own', attribute: 'Gender', threshold: 7, groups: fairSet.groups, cases: fairSet.cases }]);
    await press(labelled(fair, 'Remove'));
    checks.removingAsksFirst = !fairAsked().includes('DELETE') && await p.js(`${fair}.textContent.includes('Remove “Our own”?')`);
    await press(labelled(fair, 'Remove it'));
    await p.until('that it is gone', `${fairSay} === '“Our own” is removed.'`);
    await press(inFair('Check now'));
    await p.until('how far it is', `${fair}.querySelector('.fairness-model').textContent.includes('Being checked: 4 of 20 cases') && ${fairSay}.includes('is being checked')`);

    // The organisation's business systems.
    await press("document.querySelector('[data-tab=connections]')");
    const erp = "document.querySelector('.connections-admin')";
    const erpText = `${erp}.textContent`;
    const erpAsked = () => JSON.stringify(connectionsAsked.findLast(([m]) => m !== 'GET'));
    const erpField = (label, tag = 'input') => `[...${erp}.querySelectorAll('.connections-field')].find((f) => f.textContent.startsWith('${label}')).querySelector('${tag}')`;
    await p.until('that none is connected', `${erpText}.includes('No system is connected.')`);
    await press(labelled(erp, 'Connect a system'));
    await typeIn(erpField('Name'), 'Our ERP');
    await typeIn(erpField('Address'), 'https://erp.example.org');
    await typeIn(erpField('API key'), 'wrongwrong');
    await press(`${erp}.querySelector('form .btn-primary')`);
    await p.until('why not', `${erpText}.includes('Not connected: the system refuses the API key <img')`);
    checks.whatWasTypedStays = await p.js(`${harmless} && ${erpField('Name')}.value === 'Our ERP' && ${erpField('API key')}.type === 'password'`);
    await typeIn(erpField('API key'), 'the-right-key');
    await press(`${erp}.querySelector('form .btn-primary')`);
    await p.until('what may be asked', `${erpText}.includes('Now choose what the AI may ask it.') && !!${erp}.querySelector('fieldset')`);
    checks.connects = erpAsked() === JSON.stringify(['POST', '/connections', { kind: 'odoo', endpoint: 'https://erp.example.org', api_key: 'the-right-key', title: 'Our ERP', place: 'own', name: 'our-erp' }]);
    checks.saysWhatIsNotPossible = await p.js(`${harmless} && ${erpText}.includes('Not possible: the Odoo user may not read CRM <img') && [...${erp}.querySelectorAll('fieldset input')].map((i) => i.disabled).join() === 'false,true,false' && !${erpText}.includes('the-right-key')`);
    await p.js(`${erp}.querySelector('fieldset input').click(); { const s = ${erpField('For whom', 'select')}; s.value = 'some'; s.dispatchEvent(new Event('change')); }`);
    const place = `[...${erp}.querySelectorAll('.connections-ticks label')].find((l) => l.textContent.includes('Research'))`;
    await p.until('the workspaces', `!!${place}`);
    await press(`${erp}.querySelector('form .btn-primary')`);
    await p.until('that one has to be chosen', `${erpText}.includes('Choose at least one workspace.')`);
    await press(`${place}.querySelector('input')`);
    await p.js(`{ const s = ${erpField('With whose rights', 'select')}; s.value = 'each'; s.dispatchEvent(new Event('change')); }`);
    if (process.env.SHOTS) {
        await p.js('window.scrollTo(0, 0); new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/connections-admin.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await press(`${erp}.querySelector('form .btn-primary')`);
    await p.until('that it is saved', `${erpText}.includes('Saved.') && ${erpText}.includes('Our ERP OnOdoo 19.0') && ${erpText}.includes('May be asked for: Contacts · Research <img')`);
    checks.onlyWhatWasTicked = erpAsked() === JSON.stringify(['PUT', '/connections/our-erp', { title: 'Our ERP', workspaces: [WS2], enabled: true, asks_as: 'each', capabilities: ['contacts.search'] }]) && await p.js(`${erpText}.includes('with the rights of each person')`);
    await press(labelled(erp, 'New key'));
    checks.theAddressIsThere = await p.js(`${erpField('Address')}.value === 'https://erp.example.org' && ${erpField('API key')}.value === ''`);
    await typeIn(erpField('API key'), 'wrongwrong');
    await press(`${erp}.querySelector('form .btn-primary')`);
    await p.until('that the old one goes on', `${erpText}.includes('The key from before stays in use.')`);
    await typeIn(erpField('API key'), 'another-key');
    await typeIn(erpField('The key ends on'), new Date(Date.now() + 5 * 86400000).toISOString().slice(0, 10));
    await press(`${erp}.querySelector('form .btn-primary')`);
    await p.until('when it ends', `${erpText}.includes('Our ERP uses the new key.') && ${erpText}.includes('Its key ends in 5 days')`);
    await press(labelled(erp, 'Test'));
    await p.until('that it is away', `${erp}.querySelector('.connections-status').textContent.startsWith("Our ERP doesn't answer: the system can't be reached <img")`);
    await press(labelled(erp, 'Remove'));
    checks.removingASystemAsksFirst = !erpAsked().includes('DELETE');
    await press(labelled(erp, 'Remove it'));
    await p.until('that it is gone', `${erpText}.includes('Now delete its key in that system too.') && ${erpText}.includes('No system is connected.')`);

    // A database: its views, and the columns of each.
    const view = (name) => `[...${erp}.querySelectorAll('[data-view]')].find((v) => v.dataset.view === '${name}')`;
    const column = (name, col) => `[...${view(name)}.querySelectorAll('.connections-ticks label')].find((l) => l.textContent.trim().startsWith('${col}')).querySelector('input')`;
    await press(labelled(erp, 'Connect a system'));
    await typeIn(erpField('Name'), 'Figures');
    checks.anErpNeedsNoUser = await p.js(`!${erpField('User name')}.required && ${erpField('User name')}.closest('details') !== null`);
    // A search service of the organisation's own may need no key, and the form says what leaves.
    await p.js(`{ const s = ${erpField('What it is', 'select')}; s.value = 'web-searxng'; s.dispatchEvent(new Event('change')); }`);
    checks.aWebSearchNeedsNoKey = await p.js(`!${erpField('API key')}.required && ${erp}.textContent.includes('leave the organisation, wherever this service runs')`);
    await p.js(`{ const s = ${erpField('What it is', 'select')}; s.value = 'postgresql'; s.dispatchEvent(new Event('change')); }`);
    checks.aDatabaseNeedsAUser = await p.js(`${erpField('User name')}.required && ${erpField('Database')}.closest('details') === null && ${erpText}.includes('One that could change anything is refused.')`);
    await typeIn(erpField('Address'), 'postgresql://db.example.org');
    await typeIn(erpField('Database'), 'figures');
    await typeIn(erpField('User name'), 'reader');
    await typeIn(erpField('Password'), 'the-password');
    await press(`${erp}.querySelector('form .btn-primary')`);
    await p.until('the views', `!!${view('report.sales')} && ${erpText}.includes('There are more. Type a part of the name.')`);
    checks.connectsADatabase = erpAsked() === JSON.stringify(['POST', '/connections', { kind: 'postgresql', endpoint: 'postgresql://db.example.org', api_key: 'the-password', database: 'figures', user: 'reader', title: 'Figures', place: 'own', name: 'figures' }]);
    await press(`${view('report.sales')}.querySelector('input')`);
    checks.noColumnIsOpenAtFirst = await p.js(`${harmless} && [...${view('report.sales')}.querySelectorAll('.connections-ticks input')].map((i) => i.checked).join() === 'false,false,false'`);
    await press(`${erp}.querySelector('form .btn-primary')`);
    await p.until('that a column is missing', `${erpText}.includes('Choose at least one column of report.sales.')`);
    await press(labelled(view('report.sales'), 'All columns'));
    await press(column('report.sales', 'customer'));
    await typeIn(erpField('What it holds'), 'Sales by month');
    if (process.env.SHOTS) {
        await p.js('window.scrollTo(0, 0); new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/connections-views.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await press(`${erp}.querySelector('form .btn-primary')`);
    await p.until('that the view is open', `${erpText}.includes('Saved.') && ${erpText}.includes('Open views: report.sales')`);
    checks.onlyTheChosenColumns = erpAsked() === JSON.stringify(['PUT', '/connections/figures', { views: { 'report.sales': { about: 'Sales by month', columns: ['month', 'amount'] } }, title: 'Figures', workspaces: null, enabled: true, asks_as: 'one', capabilities: ['data.views.list', 'data.views.query'] }]);
    databaseIsAway = true;
    await press(labelled(erp, 'Change'));
    await p.until('that the others can\'t be shown', `${erpText}.includes("The other views can't be shown: the database can't be reached <img")`);
    await press(`${view('report.sales')}.querySelector('input')`);
    await press(`${erp}.querySelector('form .btn-primary')`);
    await p.until('that nothing is open', `${erpText}.includes('Nothing may be asked yet')`);
    const closed = JSON.parse(erpAsked())[2];
    checks.aViewIsClosedWithoutTheDatabase = JSON.stringify([closed.views, closed.capabilities]) === '[{},[]]';
    await press(labelled(erp, 'Remove'));
    await press(labelled(erp, 'Remove it'));
    await p.until('that the database is gone', `${erpText}.includes('No system is connected.')`);

    await press("document.querySelector('[data-tab=backup]')");
    const kit = "document.getElementById('recovery-kit').textContent";
    await p.until('the recovery kit', `${kit}.includes('out of date')`);
    checks.saysHowToMakeAKit = await p.js(`${kit}.includes('./scripts/recovery-kit.sh create') && ${kit}.includes('backup-and-restore.md')`);
    LISTS['/admin/api/nodes'] = { nodes: [], error: 'LangGraph HTTP 500' };
    await press("document.querySelector('[data-tab=nodes]')");
    await p.until('why there is no list', "document.querySelector('#nodes-list .failed')?.textContent === 'LangGraph HTTP 500'");
    violations.push(...p.violations);
    p.win.destroy();

    // The page of somebody who manages one workspace.
    p = await visit(`${base}/workspaces`);
    await p.until('the one workspace', `!!${space('Research')}`);
    checks.onlyTheirOwn = await p.js(`${harmless} && ${spaces}.querySelectorAll('.workspaces-list > li').length === 1 && !${inSpace('Research', 'Archive')} && !${spaces}.querySelector('form')`);
    await p.js(`${inSpace('Research', 'People')}.click()`);
    await p.until('who is in it', `${space('Research')}.textContent.includes('Ada (you)')`);
    checks.notLockedOut = await p.js(`!${inSpace('Research', 'Remove')}`);
    const adding = `${space('Research')}.querySelector('input[type=search]')`;
    const typed = (text) => p.js(`{ const i = ${adding}; i.value = '${text}'; i.dispatchEvent(new Event('input')); }`);
    await typed('m');
    checks.asksFromTwoLetters = !workspacesAsked.some(([, path]) => path.includes('candidates'));
    await typed('mi');
    await p.until('who can be added', `${space('Research')}.querySelector('.workspaces-people ul button')?.textContent.startsWith('Mia <img')`);
    await p.js(`${space('Research')}.querySelector('.workspaces-people ul button').click()`);
    await p.until('that they are in it', `${spacesSay}.includes('is in Research') && !!${inSpace('Research', 'Remove')}`);
    checks.addsAMember = spaceAsked() === `["PUT","/workspaces/${WS2}/members/${MIA}",{"role":"member"}]`;
    if (process.env.SHOTS) {
        await p.js('new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/workspaces.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await p.js(`${inSpace('Research', 'Let them manage it')}.click()`);
    await p.until('that they manage it', `!!${inSpace('Research', 'Only a member')}`);
    await p.js(`${inSpace('Research', 'Remove')}.click()`);
    await p.until('that they are gone', `${spacesSay}.includes('no longer in Research') && !${inSpace('Research', 'Remove')}`);
    violations.push(...p.violations);
    p.win.destroy();

    // The page of somebody's own keys.
    p = await visit(`${base}/keys`);
    await p.until('the keys', `!!${keyRow('Cameras')} && !!${labelled(inKeys, 'New key')}`);
    checks.asksForTheirOwn = await p.js(harmless) && keysAsked.at(-1)[1] === '/application-keys?mine=true';
    await p.js(`${labelled(inKeys, 'New key')}.click()`);
    await p.until('the form', `document.activeElement === ${inKeys}.querySelector('form input')`);
    checks.theDefaultWorkspaceFirst = await p.js(`${inKeys}.querySelector('select').value === '${WS}' && ${inKeys}.querySelectorAll('select option')[1].textContent.startsWith('Research <img')`);
    const nameIt = (text) => p.js(`${inKeys}.querySelector('form input').value = '${text}'; ${inKeys}.querySelector('form .btn-primary').click()`);
    await nameIt('too long');
    await p.until('why not', `${inKeys}.querySelector('form .failed')?.textContent.startsWith('Not made: a key may last 60 days at most here <img')`);
    await nameIt('My editor');
    await p.until('the key', `${inKeys}.querySelector('.keys-new').textContent.includes('https://ai.example.org/api/v1') && !${inKeys}.querySelector('form')`);
    checks.shownOnce = await p.js(`${harmless} && ${inKeys}.querySelector('.keys-new').textContent.includes('${KEY}')`);
    if (process.env.SHOTS) {
        await p.js('new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/keys.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    // Their own access to a business system.
    const own = "document.querySelector('.connections-admin')";
    checks.saysThatTheyHaveToConnect = await p.js(`${own}.checkVisibility() && ${own}.textContent.includes('Our ERP <img') && ${own}.textContent.includes('Not connected yet')`);
    const giveKey = async (key) => {
        await p.js(`${own}.querySelector('input[type=password]').value = '${key}'; ${own}.querySelector('form .btn-primary').click(); 0;`);
    };
    await p.js(`${labelled(own, 'Connect')}.click(); 0;`);
    await giveKey('wrongwrong');
    await p.until('why not', `${own}.textContent.includes('Not connected: the system refuses the API key <img')`);
    await p.js(`${own}.querySelector('input[type=date]').value = '2099-01-31'; 0;`);
    await giveKey('my-own-key');
    await p.until('that it is connected', `${own}.textContent.includes('for you now.') && !${own}.querySelector('form')`);
    checks.theKeyIsNotShown = await p.js(`${harmless} && !document.documentElement.outerHTML.includes('my-own-key')`) && JSON.stringify(ownAsked.at(-1)) === JSON.stringify(['PUT', { api_key: 'my-own-key', key_ends_on: '2099-01-31' }]);
    if (process.env.SHOTS) {
        await p.js('new Promise((r) => setTimeout(r, 900))');
        require('node:fs').writeFileSync(`${process.env.SHOTS}/own-access.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    await p.js(`${labelled(own, 'Remove')}.click(); 0;`);
    await p.until('that it is forgotten', `${own}.textContent.includes('is forgotten') && ${own}.textContent.includes('Not connected yet')`);
    // What was proposed to them there.
    const proposed = "document.querySelector('.my-changes')";
    const change = (n) => `${proposed}.querySelectorAll('li')[${n}]`;
    checks.saysWhatBecameOfAChange = await p.js(`${harmless} && ${proposed}.checkVisibility() && ${change(0)}.textContent.includes('Office <img') && ${change(0)}.textContent.includes('Nobody knows whether it was made')`);
    await p.js(`${labelled(proposed, 'Show older ones')}.click(); 0;`);
    await p.until('the older one', `${proposed}.querySelectorAll('li').length === 2 && !${labelled(proposed, 'Show older ones')}.checkVisibility()`);
    checks.theOlderOneNext = await p.js(`${change(1)}.contains(document.activeElement) && ${change(1)}.textContent.includes('Call Anna') && ${change(1)}.textContent.includes('Made')`);
    await p.js(`${change(0)}.querySelector('details').open = true; 0;`);
    checks.beforeAndAfter = await p.js(`[...${change(0)}.querySelectorAll('tbody tr')].map((r) => [...r.children].map((c) => c.textContent).join('|')).join() === 'Deadline|empty|2027-03-31'`);
    if (process.env.SHOTS) {
        await p.js(`${proposed}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        require('node:fs').writeFileSync(`${process.env.SHOTS}/my-changes.png`, (await p.win.webContents.capturePage()).toPNG());
    }
    violations.push(...p.violations);
    p.win.destroy();

    // The first page.
    p = await visit(`${base}/`);
    checks.firstPage = await p.js(`${harmless} && document.querySelector('.btn-login').getAttribute('href') === '/auth/login?next=/chat' && document.querySelector('.welcome').offsetHeight > 30`);
    if (process.env.SHOTS) require('node:fs').writeFileSync(`${process.env.SHOTS}/first-page.png`, (await p.win.webContents.capturePage()).toPNG());
    violations.push(...p.violations);
    p.win.destroy();

    // The pages around the sign-in with Keycloak.
    p = await visit(`${base}/auth/signed-out`);
    checks.signIn = await p.js(`${harmless} && document.querySelector('.btn-login').getAttribute('href') === '/auth/login' && document.querySelector('.login-container p').textContent.includes('<img')`);
    checks.signInHasItsStyle = await p.js("getComputedStyle(document.body).backgroundColor === 'rgb(13, 17, 23)'");
    violations.push(...p.violations);
    const invited = await visit(`${base}/auth/invited#${LINK}`);
    // The secret is off the address, and nothing is used before the press.
    checks.aLinkWaitsForThePerson = await invited.js("!location.href.includes('nti_') && !document.getElementById('invited-go').hidden") && !('/auth/invited' in bodies);
    await invited.js("document.getElementById('invited-go').click()");
    await invited.until('the sign-in', "location.pathname === '/auth/signed-out'");
    checks.aLinkIsUsed = bodies['/auth/invited'] === JSON.stringify({ link: LINK });
    violations.push(...invited.violations);
    invited.win.destroy();
    const half = await visit(`${base}/auth/invited#nti_half`);
    checks.halfALinkIsSaidSo = await half.js("document.getElementById('invited-go').hidden && document.getElementById('invited-status').textContent.includes('not complete')");
    half.win.destroy();
    const back = await visit(`${base}/auth/callback`);
    await back.until('that it goes on by itself', "location.pathname === '/chat'");
    violations.push(...back.violations);
    back.win.destroy();
    checks.pagesFollowThePolicy = violations.length === 0;
    checks.nothingFromElsewhere = elsewhere.length === 0;

    // The policy itself: this browser refuses to read text as HTML.
    checks.htmlIsRefused = await p.js("(() => { try { document.body.innerHTML = '<b>x</b>'; return false; } catch (e) { return e instanceof TypeError; } })()");
    finish(checks, { violations, elsewhere });
});
