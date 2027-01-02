// =============================================================================
// FILE: launcher/test-e2e/every-screen-stub-preload.js
// PURPOSE:
//   Preload for every-screen.js: a stand-in for the main process with an answer
//   to everything. The argument --world=<name> chooses the world:
//     full   a computer with models that looks after a Coordinator
//     new    a computer with nothing on it yet
//     down   nothing answers: each request fails and says why
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { contextBridge } = require('electron');
const { read, command, fits } = require('../deploy-control');
const { rulesCoordinator } = require('./rules-stand-in');
const conversationRulesStandIn = require('./conversation-rules-stand-in');
const updatesStandIn = require('./updates-stand-in');
const nodesStandIn = require('./nodes-stand-in');
const backupsStandIn = require('./backups-stand-in');
const clusterStandIn = require('./cluster-stand-in');
const modelsStandIn = require('./models-stand-in');
const trainingStandIn = require('./training-stand-in');
const workflows = require('./workflows-stand-in')('', true);
const egressStandIn = require('./egress-stand-in');
const wireguardStandIn = require('./wireguard-stand-in');
const catalog = require('../model-catalog');
const fit = require('../model-fit');
const { recommend, hardwareSummary } = require('../first-run');

const WORLD = (process.argv.find((a) => a.startsWith('--world=')) || '--world=full').slice(8);
const full = WORLD === 'full';
const CATALOGUE = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'deploy', 'docker', 'catalogue.json'), 'utf8'));
const GiB = 1024 ** 3;
const HOUR = 3600_000;
const ago = (hours) => new Date(Date.now() - hours * HOUR).toISOString();
const yes = (more) => ({ success: true, ...more });

const gpu = { index: 0, vendor: 'nvidia', model: 'NVIDIA GeForce RTX 5070 Ti', memory_mb: 16376, free_mb: 9210, percent: 31, degrees: 52 };
const computer = { totalRamBytes: 64 * GiB, gpuResult: { errors: {}, gpus: [{ vendor: 'nvidia', name: gpu.model, unified_memory: false, vram_total_mib: gpu.memory_mb, vram_free_mib: 14900 }] } };
const entries = catalog.CATALOG.map((e) => ({ ...e, downloaded: false, suit: fit.suit(e, computer), message: '' }));
const here = full ? entries.slice(0, 2) : [];
const best = recommend({ catalog: catalog.CATALOG, ...computer });
const policy = { enrolled: false, operational_mode: 'sovereign', api_formats: { chat_completions: true, responses: true, messages: true }, model_source: 'internet', local: {}, unload_after_minutes: 60, temperature_limit: 85, away_after_minutes: 15, stay_awake: true, chats: { delete_days: 0, set_by_organisation: false, unsaved_allowed: true } };
const coordinator = rulesCoordinator({ person: 'Ada' });

const seen = read(['memory_kb=65000000', 'cores=16', 'disk_kb=500000000', 'gpu=NVIDIA GeForce RTX 5070 Ti, 16376 MiB', 'has=git', 'has=python3', 'has=script', 'has=docker', 'window=zenity',
    ...(full ? ['folder=/home/ada/nettrades-platform', 'env=yes', 'phase=0', 'phase=1', 'phase=2', 'asks=yes', 'checkout=yes', 'version=v1.4.0',
        `overview=${JSON.stringify({ address: 'ai.example.org', state: 'running', modules: CATALOGUE.modules.map((m) => ({ ...m, on: m.default, state: m.default ? 'running' : 'off' })) })}`] : [])].join('\n'));
Object.assign(seen, { catalogue: CATALOGUE, how: 'here', host: 'linux', missing: null });

const service = (name, more) => ({ name: `docker-${name}-1`, service: name, image: `${name}:1`, state: 'running', health: 'healthy', status: 'Up 2 days', code: 0, ...more });
const token = (id, state, more) => ({ id, role: 'rpc_worker', created_by: 'ada', created_at: ago(3), expires_at: ago(-21), state, ...more });

const ANSWERS = {
    nodeAgentGet: yes({ data: { available: full, why: full ? '' : 'your organisation hasn\'t allowed the assistant to look into folders of this computer', changes: { available: full, why: '' }, code: { available: full, why: '' }, folders: full ? [{ name: 'reports', changes: false, path: '/home/ada/Documents/a folder with a long name/reports' }] : [] } }),
    nodeAgentCalls: yes({ data: { calls: [] } }), nodeAgentChanges: yes({ data: { available: true, why: '', folders: [] } }), nodeQuestions: yes({ questions: [] }),
    nodeDocuments: yes({ data: { available: full, why: full ? '' : 'your organisation hasn\'t allowed it', kinds: ['.docx'], limits: { file_bytes: 1 }, meaning: { state: 'absent', bytes: 309855456, waiting_passages: 0, why: full ? 'the server of the download site closed the connection' : '' }, documents: full ? [{ id: 'a'.repeat(32), name: 'a contract with a very long name that goes on and on and on, signed version 2026.docx', size: 41234, passages: 12, added_at: '2026-12-30T10:00:00Z' }, { id: 'b'.repeat(32), name: '', size: 41, passages: 1, added_at: '2026-12-30T10:00:00Z' }] : [] } }),
    nodeDocumentsAdd: yes({ cancelled: true, data: { available: true, why: '', documents: [] } }), nodeDocumentRemove: yes({}), nodeMeaningGet: yes({}), nodeMeaningRemove: yes({}), nodeDocumentPassage: yes({ data: { name: 'a.docx', passage: 1, text: 'Words.' } }),
    nodePrograms: yes({ data: { servers: full ? [{ name: 'notes', command: '/opt/notes/notes-server', args: ['--folder', '/home/ada/Documents/a folder with a long name/notes'], settings: ['NOTES_TOKEN'], program: '/opt/notes/notes-server', on: true, state: 'ready', running: true,
        tools: [{ name: 'find_notes', description: 'Finds notes that have a text.', parameters: { type: 'object', properties: { text: { type: 'string' } } }, digest: 'a', use: 'always', reads: true }] }] : [] } }),
    ...Object.fromEntries(['Put', 'Remove', 'Check', 'Approve', 'Use'].map((name) => [`nodeProgram${name}`, yes({ data: {} })])),
    nodeAgentAdd: yes({ cancelled: true, data: { available: true, why: '', folders: [] } }), nodeAgentRemove: yes({ data: { available: true, why: '', folders: [] } }),
    getPlatform: { platform: 'linux', arch: 'x64', version: '1.4.0', isPackaged: true, proxyUrl: 'http://localhost' },
    computerState: { gpus: [gpu], error: null, memory_mb: 65536 },
    viewLevelGet: yes({ level: 'advanced' }), viewLevelSet: yes(), themeGet: yes({ theme: 'system' }), themeSet: yes(),
    firstRunGet: yes({ done: true, hardware: hardwareSummary(computer), privacy: '🔴 100% Sovereign AI: your questions and files stay on this computer.', recommendation: { entry: best.entry, fits: best.fits, reason: best.reason, now: best.now } }),
    firstRunSet: yes(), getUpdateStatus: { downloaded: false, version: null, notice: false }, updatePlanGet: yes({ restart: full, from: 2, to: 5 }), updatePlanSet: yes(),
    updateStateGet: yes({ current: '1.4.0', enabled: true, reason: '', status: full ? 'downloading' : 'uptodate', version: full ? '1.5.0' : null, percent: 41, downloaded: false, checkedAt: ago(1) }),
    coordinatorUpdates: full ? yes({ text: 'Installed: 1.4.0\nAutomatic updates: on, between 02:00 and 04:00\nLast update: 1.4.0, three days ago' }) : { success: false, error: 'There is no Coordinator on this computer.' },

    nodeStatus: yes({ address: '127.0.0.1:47800', service: full, data: { engine_check: { done: true, ok: true } } }), nodeInstallService: yes(),
    nodeCatalog: yes({ dockerOnly: [], modelSource: 'internet', searchEnabled: true, modelSourceText: '', recommended: best.entry.id, entries: entries.map((e) => ({ ...e, downloaded: here.includes(e) })) }),
    nodeModelAdmission: yes({ loaded: here.length ? here[0].filename : '', models: here.map((e) => ({ id: e.filename, name: e.name, size_bytes: e.approx_size_bytes, badge: 'green', decision: 'allow', message: '', quant: e.quant, maker: e.maker, licence: e.licence, version: fit.versionText(e.quant), suit: e.suit })) }),
    nodeDownloads: yes({ freeBytes: 412 * GiB, downloads: full ? [{ id: '0000000000000001', filename: entries[2].filename, name: entries[2].name, state: 'running', phase: 'downloading', downloaded_bytes: 0.63 * entries[2].approx_size_bytes, total_bytes: entries[2].approx_size_bytes, bytes_per_second: 38e6, resumable: true, site: 'huggingface' }] : [] }),
    nodeAdmissionSettingsGet: yes({ allowOversizedModels: false }), hfSearchSettingsGet: yes({ enabled: true }), downloadSitesGet: yes({ preferred: 'huggingface', autoFallback: false }),
    nodeConversations: yes({ data: { conversations: full ? [['1', 'A letter to our landlord about the heating', 3], ['2', 'Plan a garden', 200]].map(([n, title, hours]) => (
        { id: `00000000-0000-4000-8000-00000000000${n}`, title, own: true, created_at: ago(hours), changed_at: ago(hours) })) : [] } }),
    nodePresets: yes({ data: { presets: full ? [{ id: '00000000-0000-4000-8000-00000000000a', name: 'Letters to customers, polite and with our address at the end', text: 'Be polite.', changed_at: ago(5) }] : [] } }),
    nodeKeysList: yes({ data: { keys: full ? [{ id: '0000000000000001', name: 'Notes', scopes: ['chat'], last4: 'Zx9Q', last_used: ago(2), expires_at: null }] : [] } }),
    nodePolicyGet: yes({ data: policy }), nodeSellingEligibility: yes({ data: { can_sell: false, supported: true, reasons: [{ code: 'gvisor', message: 'gVisor is not installed.' }] } }),
    nodeWireGuardStatus: { success: false, error: 'the NODE does not manage it on this system' },

    getServerUrl: 'http://localhost', getHubConfig: { langgraph_url: 'http://localhost:8000', dynamo_url: 'http://localhost:8001/v1' },
    operationalModeGet: full ? yes({ scope: 'organisation', data: { mode: 'sovereign', changed_by: '', changed_at: null, connected: { marketplace: [], external: [] } } }) : yes({ scope: 'computer', data: policy }),
    getPlatformGPUs: yes({ data: { local: [gpu], errors: [], nodes: full ? [
        { node_id: '1', hostname: 'workshop', role: 'GPU worker', status: 'online', gpu_count: 2, vram_mb: 49152, utilisation: [{ index: 0, percent: 71 }, { index: 1, percent: 8 }], addresses: ['10.10.10.4:50052'], last_seen: ago(0.001) },
        { node_id: '2', hostname: 'reception', role: 'NODE', status: 'offline', gpu_count: 1, vram_mb: 8192, utilisation: [], addresses: [], last_seen: ago(26) }] : [] } }),
    getClusterState: full ? yes({ data: { id: 'c1', name: 'Workshop cluster', running: true, model: 'big-model', memory_mb: 65536, engine: { state: 'ready', places: 2, context_tokens: 32768, why: '' }, computers: [{ name: 'workshop', memory_mb: 49152, online: true, in_use: true }, { name: 'reception', memory_mb: 16384, online: false, in_use: false }],
        layer_assignment: { 1: { hostname: 'workshop', wg_ip: '10.10.10.4', rpc_port: 50052, start_layer: 0, end_layer: 47, share: 1 } }, allow_rpc_partial_fallback: true } }) : yes({ data: null }),
    getActiveTrack: yes({ track: full ? 'local' : null, event: full ? { ts: ago(0.2), track: 'local', event: 'selected', detail: 'quick-model' } : null }),
    getRoutingEvents: yes({ events: full ? [{ ts: ago(1), track: 'rpc', event: 'preflight_ok', detail: 'big-model' }, { ts: ago(0.2), track: 'local', event: 'selected', detail: 'quick-model' }] : [] }),
    listTokens: yes({ tokens: full ? [token(5, 'open'), token(4, 'used', { used_by_node_key: 'nd-0123' })] : [] }),

    deployLook: seen, deployStatus: full ? { running: false, cancelled: false, code: 0, action: 'backup', setup: null, module: null, backup: null, lines: ['Backup finished'], phase: null, text: './scripts/nettrades backup' } : null,
    listContainers: full ? yes({ containers: [service('langgraph-server'), service('postgres'), service('keycloak', { health: 'starting' }), service('grafana', { state: 'exited', code: 1, health: '' }), service('infra-migrate', { state: 'exited', health: '' }), service('nettrades-ui')] }) : { success: false, error: 'There is no Coordinator on this computer.' },
    containerLogs: yes({ logs: 'Ready.\n' }),
    listBackups: full ? yes({ backups: [{ name: 'nettrades-backup-20261226-020000.tar.gz', size: 412e6, created: Date.now() - 9 * HOUR }, { name: 'nettrades-backup-20261225-020000.tar.gz', size: 409e6, created: Date.now() - 33 * HOUR }] }) : { success: false, error: 'There is no Coordinator on this computer.' },
    listModels: yes({ canDownload: false, models: [] }),

    signInState: yes({ address: 'https://ai.example.org', waiting: false, ended: '', organisation: 'ai.example.org', remembered: true, person: full ? { id: 'prn_1', name: 'Ada', email: 'ada@example.org', roles: ['admin'], leads: true } : null }),

    spellingGet: yes({ bySystem: false, languages: [{ id: 'en-GB', name: 'English (UK)', on: true }, { id: 'nl', name: 'Nederlands', on: false }], words: full ? ['Nettrades'] : [] }),

    // What a button does. The screens don't change: what they show is above.
    spellingSet: yes(), spellingForget: yes(),
    operationalModeSet: yes(), openExternal: yes(), checkForUpdate: yes(), saveServerUrl: yes(), saveHubConfig: yes(), signInBegin: yes(), signInCancel: yes(), signOut: yes(),
    nodeLoadModel: yes(), nodeUnloadModel: yes(), nodeCatalogDownload: yes(), nodeDownloadPause: yes(), nodeDownloadRemove: yes(), nodeDownloadResume: yes(), nodeModelDelete: yes(),
    nodeKeyCreate: yes({ data: { key: 'ntk_example', id: '0000000000000002' } }), nodeKeyRevoke: yes(),
    startAllContainers: yes(), stopAllContainers: yes(), startContainer: yes(), stopContainer: yes(), restartContainer: yes(),
    switchCluster: yes(), createToken: yes({ id: 7, kind: 'join', token: 'nte2.example', ca_pin: 'sha256:ab' }), revokeToken: yes(), forgetEnrolmentToken: yes(), saveEnrolmentToken: yes(),
};
const ALWAYS = ['getPlatform', 'viewLevelGet', 'getServerUrl', 'getHubConfig', 'firstRunGet', 'themeGet'];

const calls = [];
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) {
    const answer = WORLD === 'down' && !ALWAYS.includes(name) ? { success: false, error: 'It does not answer.' } : ANSWERS[name];
    api[name] = async (...args) => {
        calls.push(name);
        if (answer === undefined) throw new Error(`${name} has no answer in every-screen-stub-preload.js`);
        return answer;
    };
}
for (const name of ['onDeployEvent', 'onChatText', 'onNodeQuestions', 'onSignIn', 'onConfirmPerson', 'onUpdateStatus']) api[name] = () => () => {};
if (WORLD !== 'down') {
    api.deployPlan = async (request) => { const { text } = command(CATALOGUE, seen, request); const setup = CATALOGUE.setups.find((s) => s.id === request.setup); return { text, how: 'here', possible: true, fits: setup ? fits(setup, seen) : [] }; };
    api.coordinatorRequest = async ({ method, path: address, body, workspace }) => {
        if (/^\/(studio|identity\/me|v1\/models)/.test(address)) return { ok: true, status: 200, data: workflows.answer(method, address, body, workspace)[0] };
        if (address === '/conversation-access') return { ok: true, status: 200, data: { access: [], max_days: 90, may_change: true } };
        if (address.startsWith('/conversation-rules')) return { ok: true, status: 200, data: conversationRulesStandIn().answer(method, address, body && JSON.stringify(body))[0] };
        if (address === '/node-policy') return { ok: true, status: 200, data: nodesStandIn().answer(method, address, body && JSON.stringify(body))[0] };
        if (address.startsWith('/backups')) return { ok: true, status: 200, data: backupsStandIn().answer(method, body && JSON.stringify(body))[0] };
        if (address === '/recovery-kit') return { ok: true, status: 200, data: backupsStandIn().kit() };
        if (address.startsWith('/updates')) return { ok: true, status: 200, data: updatesStandIn().answer(method, address, body && JSON.stringify(body))[0] };
        if (address.startsWith('/model-store')) return { ok: true, status: 200, data: modelsStandIn().answer(method, body && JSON.stringify(body))[0] };
        if (address.startsWith('/training')) return { ok: true, status: 200, data: trainingStandIn('', true).answer(method, address.slice('/training'.length), body && JSON.stringify(body))[0] };
        if (address.startsWith('/egress')) return { ok: true, status: 200, data: egressStandIn() };
        if (address.startsWith('/api/wireguard')) return { ok: true, status: 200, data: wireguardStandIn().answer(method, address, body && JSON.stringify(body))[0] };
        if (address === '/nodes') return { ok: true, status: 200, data: { nodes: [...clusterStandIn().answer(method, address)[0].nodes, ...nodesStandIn().computers], models: nodesStandIn().models } };
        if (/^\/(rpc-|nodes)/.test(address)) return { ok: true, status: 200, data: clusterStandIn().answer(method, address, body)[0] };
        if (!/^\/(model-rules|router-policy|inference)/.test(address)) return { ok: false, status: 503, error: 'This part has no stand-in.' };
        const { status, data } = coordinator.answer(method, address, body);
        return { ok: status < 400, status, data };
    };
}
contextBridge.exposeInMainWorld('api', api);
contextBridge.exposeInMainWorld('testCalls', () => calls);
