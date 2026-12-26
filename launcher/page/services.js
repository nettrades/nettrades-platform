// =============================================================================
// FILE: launcher/page/services.js
// PURPOSE:
//   Library, Services: the programs of the Coordinator on this computer. What
//   doesn't work stands first, with its log one click away.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, views, head, chip, action, empty, problem, ask, reason, askFirst, showToast, openDialog, closeDialog, openDeployStep, copyButton */

// What each service (deploy/docker/docker-compose.yaml) is for. One that
// isn't here is shown with its own name.
const SERVICES = {
    traefik: ['Entrance', 'takes every request from the network, encrypted'], 'nettrades-ui': ['Web interface', 'the pages that people see'],
    'langgraph-server': ['AI Router', 'answers questions and runs the agents'], keycloak: ['Sign-in', 'accounts and passwords'], postgres: ['Database', 'everything that is kept'],
    valkey: ['Short-term memory', 'what is needed for a moment'], openbao: ['Safe', 'passwords and keys'], 'openbao-unseal': ['Safe, opening', 'opens it after a restart'],
    'infra-migrate': ['Database changes', 'runs once at each update'], 'connector-gateway': ['Business systems', 'asks them for the AI'], 'document-reader': ['Document reader', 'reads PDF and office files'],
    embedder: ['Document search', 'finds documents by their meaning'], clamav: ['Malware scanner', 'checks uploads'], 'llama-cpp': ['Models', 'runs the model on this computer'],
    'llama-rpc-master': ['Cluster', 'one model on several computers'], dynamo: ['Data centre engine', 'for servers with large graphics cards'], asr: ['Speech to text', 'takes dictation'], 'llama-asr': ['Speech model', 'understands speech'],
    prometheus: ['Measurements', 'collects numbers'], grafana: ['Charts', 'shows the numbers'], alertmanager: ['Alarms', 'tells administrators'], node_exporter: ['Computer numbers', 'memory, disk and load'], 'postgres-exporter': ['Database numbers', 'load and size'],
};

/** How a service is: [word, kind, order]. The lowest order is shown first. */
function serviceState({ state, health, code }) {
    if (state === 'running') return { unhealthy: ['Does not answer', 'bad', 0], starting: ['Starting', 'warn', 1] }[health] || ['Running', 'good', 3];
    if (state === 'restarting') return ['Fails and starts again', 'bad', 0];
    if (state === 'exited' && code === 0) return ['Finished', '', 4];
    return state === 'exited' ? [`Stopped (code ${code})`, 'bad', 0] : [state === 'paused' ? 'Paused' : 'Not started', 'warn', 2];
}

views.containers = function () {
    const list = h('div', { id: 'services' }, h('p', { class: 'muted' }, 'Looking…'));
    const all = h('div', { class: 'buttons' });
    const nameOf = (service) => (SERVICES[service] || [service])[0];

    async function draw() {
        const r = await ask('listContainers');
        fill(all);
        if (!r.success) {
            fill(list, /no coordinator|not installed/i.test(reason(r))
                ? empty('library', 'No Coordinator on this computer', 'After an installation, its programs are here.', action('Install one', () => switchTab('deploy'), 'btn-primary'))
                : problem('The services can’t be shown', reason(r), draw));
            return;
        }
        if (!r.containers.length) {
            fill(list, empty('library', 'Nothing is started', 'The Coordinator is installed, but none of its programs run.', action('Start it', () => openDeployStep({ action: 'start' }), 'btn-primary')));
            return;
        }
        fill(all, action('Start all', () => change('startAllContainers', [], 'Everything is starting')), action('Stop all', async () => {
            if (await askFirst('Stop every service?', 'Nobody can use the Coordinator until it is started again. Nothing is deleted.', 'Stop all', 'btn-danger')) await change('stopAllContainers', [], 'Everything is stopped');
        }));
        const rows = r.containers.map((c) => ({ ...c, is: serviceState(c) })).sort((a, b) => a.is[2] - b.is[2] || nameOf(a.service).localeCompare(nameOf(b.service)));
        fill(list, h('div', { class: 'rows' }, rows.map((c) => {
            const [name, about] = SERVICES[c.service] || [c.service, c.image];
            const [word, kind] = c.is;
            const label = (what) => ({ 'aria-label': `${what}: ${name}` });
            return h('div', { class: 'row service', 'data-service': c.service },
                h('div', { class: 'row-what' }, h('strong', {}, name), h('p', {}, `${about} · ${c.service}`)), chip(word, kind),
                h('div', { class: 'buttons' }, action('Log', () => showLog(c.service, name), 'btn-sm', label('Log')),
                    c.state === 'running' ? action('Restart', () => change('restartContainer', [c.service], `${name} is started again`), 'btn-sm', label('Restart'))
                        : c.is[2] !== 4 && action('Start', () => change('startContainer', [c.service], `${name} is starting`), 'btn-sm', label('Start')),
                    c.state === 'running' && action('Stop', async () => {
                        if (await askFirst(`Stop ${name}?`, 'What needs it stops working until it is started again. Nothing is deleted.', 'Stop', 'btn-danger')) await change('stopContainer', [c.service], `${name} is stopped`);
                    }, 'btn-sm', label('Stop'))));
        })));
    }
    async function change(name, args, done) {
        const r = await ask(name, ...args);
        showToast(r.success ? done : `It did not work: ${reason(r)}`, r.success ? 'success' : 'error', r.success ? 5000 : 10000);
        if (list.isConnected) await draw();
    }
    async function showLog(service, name) {
        const text = h('pre', { class: 'log', tabindex: '0', 'aria-label': `Log of ${name}` }, 'Reading…');
        const read = async () => {
            const r = await ask('containerLogs', service, 500);
            text.textContent = r.success ? r.logs.trim() || 'It has written nothing.' : `The log can't be read: ${reason(r)}`;
            text.scrollTop = text.scrollHeight;
        };
        openDialog([h('h2', {}, `Log: ${name}`), text, h('div', { class: 'buttons' }, action('Read again', read), copyButton(() => text.textContent), action('Close', closeDialog))], { className: 'wide', label: `Log of ${name}` });
        await read();
    }
    draw();
    return h('div', {}, head('Services', 'The programs that make up the Coordinator on this computer.', all, action('Refresh', draw), action('Check everything', () => openDeployStep({ action: 'check' }))), list);
};
