// =============================================================================
// FILE: launcher/page/cluster.js
// PURPOSE:
//   The cluster: several computers that run one large model together
//   (src/core/rpc_scheduler.py). It is looked at again every few seconds while
//   it is open and running, because it changes by itself: it loads its model,
//   and computers come and go.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, views, state, head, chip, action, problem, empty, facts, gigabytes, ask, reason, askFirst, showToast, webInstead, switchTab, callCoordinator, ClusterAdmin */

const CLUSTER_STATES = {
    off: ['Off', ''], waiting: ['Waiting for its computers', 'warn'], starting: ['Loading the model', 'info'], ready: ['Ready', 'good'],
    failed: ['Not running, it is tried again by itself', 'bad'],
};
const CLUSTER_LOOK_MS = 3000;

views.cluster = function () {
    let cluster = null;
    let asked = 0; // an answer that comes after a newer question is dropped
    const status = h('div', { id: 'cluster-status' }, h('p', { class: 'muted' }, 'Looking…'));
    const start = action('Start', () => change(true), 'btn-primary', { id: 'cluster-start', hidden: '' });
    const stop = action('Stop', () => change(false), '', { id: 'cluster-stop', hidden: '' });
    const page = h('div', {}, head('Cluster', 'Several computers run one model that is too large for each of them. It makes a larger model possible, not a faster answer.',
        action('Refresh', look, '', { id: 'cluster-refresh' }), stop, start), status);
    const setup = ClusterAdmin.panel({ call: callCoordinator, changed: look }); // (#615)

    async function look() {
        const mine = ++asked;
        const r = await ask('getClusterState');
        if (mine !== asked) return;
        cluster = r.success ? r.data : null;
        start.hidden = !cluster;
        start.textContent = cluster && cluster.running ? 'Start again' : 'Start';
        stop.hidden = !(cluster && cluster.running);
        // What it is made of can be changed as soon as the Coordinator answers.
        if (r.success && !setup.isConnected) { page.append(setup); setup.refresh(); }
        if (!r.success) { setup.remove(); fill(status, problem('The cluster can’t be shown', reason(r), look), webInstead()); return; }
        if (!cluster) { fill(status, empty('computers', 'No cluster yet', 'Add computers with a graphics card first. Then put them together below.', action('Add a computer', () => switchTab('tokens')))); return; }
        draw();
    }

    function draw() {
        const { engine, computers } = cluster;
        const [word, kind] = CLUSTER_STATES[engine.state] || ['Unknown', ''];
        const doing = (c) => (!c.online ? ['Offline', 'bad'] : c.in_use ? ['In use', 'good'] : cluster.running ? ['Joins at the next start', 'warn'] : ['Online', 'good']);
        const layers = Object.values(cluster.layer_assignment || {});
        fill(status,
            h('section', { class: 'card' }, h('div', { class: 'card-head' }, h('h3', {}, cluster.name), chip(word, kind)),
                facts([['Model', cluster.model || 'None chosen yet'], ['Answers at once', engine.places], ['Longest conversation', engine.context_tokens && `${engine.context_tokens.toLocaleString()} tokens`]]),
                engine.why && h('p', { class: 'warn-text' }, engine.why)),
            h('section', { class: 'section', id: 'cluster-computers' },
                h('h3', {}, `Computers (${computers.filter((c) => c.online).length} of ${computers.length} online, ${gigabytes(cluster.memory_mb)})`),
                computers.length ? h('div', { class: 'rows' }, computers.map((c) => h('div', { class: 'row' }, h('div', { class: 'row-what' }, h('strong', {}, c.name)), h('span', { class: 'muted' }, gigabytes(c.memory_mb)), chip(...doing(c)))))
                    : h('p', { class: 'muted' }, 'None yet. Choose them below.')),
            layers.length > 0 && h('details', { class: 'section', id: 'layer-assignment-card' }, h('summary', {}, 'How the model was shared out at the last start'),
                h('div', { class: 'card table-box' }, h('table', { class: 'table' }, h('thead', {}, h('tr', {}, ['Computer', 'Address', 'Layers', 'Share'].map((t) => h('th', {}, t)))),
                    h('tbody', {}, layers.map((v) => h('tr', {}, h('td', {}, v.hostname), h('td', { class: 'mono' }, `${v.wg_ip}:${v.rpc_port}`),
                        h('td', {}, v.end_layer < v.start_layer ? 'none' : `${v.start_layer} to ${v.end_layer}`), h('td', {}, `${(v.share * 100).toFixed(1)}%`))))))));
    }

    async function change(on) {
        const lost = 'Answers that are being written now are lost.';
        if (cluster.running && !await askFirst(on ? 'Start the cluster again?' : 'Stop the cluster?', on ? `It starts with every computer that is online now. ${lost}` : lost, on ? 'Start again' : 'Stop')) return;
        const r = await ask('switchCluster', { id: cluster.id, on });
        if (!r.success) showToast(`Not ${on ? 'started' : 'stopped'}: ${reason(r)}`, 'error', 9000);
        else showToast(on ? 'The cluster is starting. Loading the model takes a while.' : 'The cluster is off.', on ? 'info' : 'success');
        setup.refresh();
        await look();
    }

    queueMicrotask(look);
    const again = setInterval(() => {
        if (!page.isConnected) clearInterval(again);
        else if (cluster && cluster.running) look();
    }, CLUSTER_LOOK_MS);
    return page;
};
