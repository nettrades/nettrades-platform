// =============================================================================
// FILE: launcher/cluster-admin.js
// PURPOSE:
//   Making a cluster on the screen (#615): its computers, its model, changing
//   and removing it (/rpc-clusters, /rpc-models and /nodes of src/core/app.py).
//   For the Launcher's Cluster page and the Coordinator's admin console, below
//   the part that says what the cluster is doing and that starts and stops it:
//     ClusterAdmin.panel({ call, changed })
//   changed() is called after each change, so that part can look again. It looks
//   as the connections do (connections-admin.css). The image of the web pages
//   holds a copy of this file and dom.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const gb = (mb) => `${(mb / 1024).toFixed(1)} GB`;
    const sum = (numbers) => numbers.reduce((a, b) => a + b, 0);
    const several = (n, what) => `${n} ${what}${n === 1 ? '' : 's'}`;
    const LOST = 'Answers that are being written now are lost, and nobody gets one from the cluster until the model is loaded.';

    /** Why it was not done, for a person. */
    function failure(r) {
        const detail = r.data && r.data.detail;
        const said = detail && (typeof detail === 'string' ? detail : detail.error);
        return said || r.error || `HTTP ${r.status}`;
    }

    /**
     * The computers to choose from: [{ key, name, memory_mb, online, elsewhere }].
     * nodes: from GET /nodes. elsewhere names the other cluster that has it. One
     * that is in the cluster stays in the list when nobody has heard of it lately.
     */
    function computersFor(cluster, clusters, nodes) {
        const owner = new Map(clusters.flatMap((c) => c.members.map((key) => [key, c])));
        const own = cluster ? cluster.computers : [];
        const seen = nodes.filter((n) => n.role === 'rpc_worker').map((n) => ({ key: n.node_id, name: n.hostname, memory_mb: n.vram_total_mb || 0, online: n.is_healthy }));
        const silent = own.filter((c) => !seen.some((s) => s.key === c.node_key)).map((c) => ({ key: c.node_key, name: c.name, memory_mb: c.memory_mb || 0, online: false }));
        return [...seen, ...silent].map((c) => {
            const other = owner.get(c.key);
            return { ...c, elsewhere: other && (!cluster || other.id !== cluster.id) ? other.name : '' };
        }).sort((a, b) => a.name.localeCompare(b.name));
    }

    /** Whether these computers can hold the model: { ok, text }. */
    function fit(model, computers) {
        const has = sum(computers.map((c) => c.memory_mb));
        const there = sum(computers.filter((c) => c.online).map((c) => c.memory_mb));
        const together = computers.length === 1 ? 'the computer has' : 'the computers have together';
        if (!model) return { ok: false, text: '' };
        if (!computers.length) return { ok: false, text: `${model.name} needs ${gb(model.needs_mb)} of graphics memory. Choose computers.` };
        if (has < model.needs_mb) return { ok: false, text: `Too little: ${model.name} needs ${gb(model.needs_mb)}, and ${together} ${gb(has)}.` };
        if (there < model.needs_mb) return { ok: true, text: `Enough when all are there: ${model.name} needs ${gb(model.needs_mb)}, and those that are online now have ${gb(there)}. It waits for the others.` };
        return { ok: true, text: `It fits: ${model.name} needs ${gb(model.needs_mb)}, and ${together} ${gb(has)}.` };
    }

    /**
     * The requests that make the cluster what the form says, in this order:
     * [[method, path, body]]. What it gains comes before the new model and what
     * it loses after it, so one that runs can hold its model all the time.
     */
    function steps(cluster, { name, file, keys }) {
        const at = `/rpc-clusters/${cluster.id}`;
        const now = cluster.members;
        const same = (a, b) => a.length === b.length && a.every((k) => b.includes(k));
        const both = [...new Set([...now, ...keys])];
        const change = { ...(name !== cluster.name && { name }), ...(file !== cluster.model_file && { model_file: file }) };
        return [
            !same(both, now) && ['PUT', `${at}/members`, { node_keys: both }],
            Object.keys(change).length > 0 && ['PATCH', at, change],
            !same(keys, both) && ['PUT', `${at}/members`, { node_keys: keys }],
        ].filter(Boolean);
    }

    /**
     * When the rule of the organisation keeps questions away from the cluster's
     * model: { text, rule }, with the rule that would let it answer. Else null.
     * rules: from GET /model-rules.
     */
    function advice(rules, model) {
        const { choice, models, default_model: usual, other_models, temperature, seed } = rules.organisation;
        const rule = { choice, models, default_model: usual, other_models, temperature, seed };
        if (choice === 'fixed' && models[0] !== model) return { text: `The rule of your organisation lets only ${models[0]} answer, so nobody gets an answer from ${model}.`, rule: { ...rule, models: [model], default_model: model } };
        if (choice === 'listed' && !models.includes(model)) return { text: `${model} isn't among the models that people may choose.`, rule: { ...rule, models: [...models, model], default_model: model } };
        const first = usual || (rules.installation_default_from === 'setting' ? rules.installation_default : '');
        if (choice === 'any' && first && first !== 'auto' && first !== model) return { text: `A question that names no model goes to ${first}, not to ${model}.`, rule: { ...rule, default_model: model } };
        return null;
    }

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);

    function panel({ call, changed = () => {} }) {
        let has = null; // { clusters, may_change, nodes, models, unusable, rules }
        const inside = h('div', {});
        const status = h('p', { class: 'connections-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };
        // The same one as above: the one that is started, otherwise the first.
        const shown = () => has.clusters.find((c) => c.running) || has.clusters[0] || null;

        function form() {
            let cluster = shown();
            const running = Boolean(cluster && cluster.running);
            const computers = computersFor(cluster, has.clusters, has.nodes);
            const chosen = new Set(cluster ? cluster.members : []);
            let file = cluster ? cluster.model_file : '';
            const name = h('input', { type: 'text', required: true, maxlength: 100, value: cluster ? cluster.name : '', autocomplete: 'off' });
            const models = h('div', { class: 'connections-ticks', role: 'radiogroup', 'aria-label': 'Model' });
            const result = h('p', { class: 'connections-status', role: 'status' });
            const wrong = h('p', { class: 'connections-status failed', role: 'alert' });
            const send = h('button', { type: 'submit', class: 'btn btn-primary' }, cluster ? running ? 'Save and start again' : 'Save' : 'Make the cluster');
            const picked = () => computers.filter((c) => chosen.has(c.key));

            function look() {
                const now = fit(has.models.find((m) => m.file === file), picked());
                result.textContent = now.text;
                for (const small of models.querySelectorAll('small')) {
                    const model = has.models.find((m) => m.file === small.dataset.file);
                    const missing = model.needs_mb - sum(picked().map((c) => c.memory_mb));
                    small.textContent = `needs ${gb(model.needs_mb)}${missing > 0 && chosen.size ? `, ${gb(missing)} more than you chose` : ''}`;
                }
                // One that runs would lose its model. One that is off can wait.
                send.disabled = running && !now.ok;
            }

            async function save() {
                wrong.textContent = '';
                send.disabled = true;
                let made = cluster;
                let r = { ok: true };
                if (!made) {
                    r = await call('POST', '/rpc-clusters', { name: name.value.trim(), model_file: file });
                    if (r.ok) made = r.data;
                }
                for (const step of r.ok ? steps(made, { name: name.value.trim(), file, keys: [...chosen] }) : []) {
                    r = await call(...step);
                    if (!r.ok) break;
                }
                if (r.ok || (made && !cluster)) {
                    await refresh();
                    say(r.ok ? (cluster ? 'Saved.' : 'The cluster is made. Start it above when you are ready.') : `The cluster is made, but not finished: ${failure(r)}`, !r.ok);
                } else {
                    // A part of it may be saved already, so the next try begins with what is there now.
                    const why = `Not saved: ${failure(r)}`;
                    if (!await load()) cluster = shown() || cluster;
                    look();
                    wrong.textContent = why;
                }
                changed();
            }

            const tick = (c) => h('label', { class: 'backups-tick' },
                h('input', { type: 'checkbox', checked: chosen.has(c.key), disabled: Boolean(c.elsewhere), change: (e) => { if (e.target.checked) chosen.add(c.key); else chosen.delete(c.key); look(); } }),
                h('span', {}, c.name, h('small', {}, `${gb(c.memory_mb)}${c.online ? '' : ' · offline'}${c.elsewhere ? ` · in the cluster ${c.elsewhere}` : ''}`)));
            models.replaceChildren(...has.models.map((m) => h('label', { class: 'backups-tick' },
                h('input', { type: 'radio', name: 'cluster-model', value: m.file, checked: m.file === file, change: () => { file = m.file; look(); } }),
                h('span', {}, m.name, h('small', { 'data-file': m.file })))));
            const el = h('form', { class: 'connections-form', submit: (e) => { e.preventDefault(); return save(); } },
                h('label', { class: 'connections-field' }, h('span', {}, 'Name'), name),
                h('fieldset', {}, h('legend', {}, 'Computers'), computers.length ? h('div', { class: 'connections-ticks' }, computers.map(tick))
                    : h('p', { class: 'connections-hint' }, 'No computer lends its graphics card yet. Install one as a GPU worker first; it appears here when it has joined.')),
                h('fieldset', {}, h('legend', {}, 'Model'), has.models.length ? models
                    : h('p', { class: 'connections-hint' }, 'The Coordinator has no model for a cluster yet. On the server, ./scripts/download-model.sh gets one.'),
                has.unusable.length > 0 && h('details', {}, h('summary', {}, `${several(has.unusable.length, 'file')} can't be used`), h('ul', {}, has.unusable.map((u) => h('li', {}, h('small', {}, `${u.file}: ${u.why_not}`)))))),
                result,
                h('p', { class: 'connections-hint' }, running ? `The cluster starts again with this. ${LOST}` : 'Once it is started, this model answers every question that names no model, unless a rule says otherwise.'),
                h('div', { class: 'connections-buttons' }, send, button('Cancel', () => { say(''); show(); })),
                wrong);
            say('');
            inside.replaceChildren(el);
            look();
            name.focus();
        }

        function remove(cluster) {
            inside.replaceChildren(h('form', {
                class: 'connections-form',
                submit: async (e) => {
                    e.preventDefault();
                    const r = await call('DELETE', `/rpc-clusters/${cluster.id}`);
                    await refresh();
                    say(r.ok ? 'The cluster is gone. Its computers are still there, and can go into another one.' : `Not removed: ${failure(r)}`, !r.ok);
                    changed();
                },
            }, h('p', {}, h('strong', {}, `Remove the cluster ${cluster.name}?`), ' Its computers and the model stay.'),
            h('div', { class: 'connections-buttons' }, button('Go back', show), h('button', { type: 'submit', class: 'btn btn-danger' }, 'Remove it'))));
            inside.querySelector('button').focus();
        }

        function follow(cluster) {
            const found = cluster.running && has.rules && advice(has.rules, cluster.model);
            if (!found) return null;
            return h('div', { class: 'connections-row cluster-advice' },
                h('span', {}, h('strong', { class: 'connections-look' }, `⚠️ ${found.text}`), h('small', {}, 'Workspaces with a rule of their own keep it.')),
                has.may_change && button(`Let ${cluster.model} answer`, async () => {
                    const r = await call('PUT', `/model-rules/organisation?version=${has.rules.version}&even_if_not_served=true`, found.rule);
                    await refresh();
                    say(r.ok ? 'The rule is changed.' : `Not changed: ${failure(r)}`, !r.ok);
                }));
        }

        function show() {
            const cluster = shown();
            const others = has.clusters.length - 1;
            inside.replaceChildren(...[
                h('div', { class: 'connections-row' },
                    h('span', {}, cluster ? [h('strong', {}, cluster.name), h('small', {}, `${several(cluster.members.length, 'computer')} · ${cluster.model_file || 'no model chosen yet'}`)]
                        : 'Put the graphics cards of several computers together, for a model that is too large for each of them.'),
                    has.may_change && h('span', { class: 'connections-buttons' }, ...(cluster
                        ? [button('Change', form), !cluster.running && button('Remove', () => remove(cluster))].filter(Boolean)
                        : [button('Make a cluster', form, 'primary')]))),
                cluster && follow(cluster),
                cluster && cluster.model && !cluster.running && h('p', { class: 'connections-hint' }, `Once it is started, ${cluster.model} answers every question that names no model, unless a rule says otherwise. Loading it takes a while.`),
                others > 0 && h('p', { class: 'connections-hint' }, `There ${others === 1 ? 'is another cluster' : `are ${others} other clusters`}. One runs at a time.`),
            ].filter(Boolean));
        }

        async function load() {
            const [clusters, nodes, models, rules] = await Promise.all(['/rpc-clusters', '/nodes', '/rpc-models', '/model-rules'].map((path) => call('GET', path)));
            const bad = [clusters, nodes, models].find((r) => !r.ok);
            if (bad) return failure(bad);
            // Without the rules the cluster can still be made; it only says less.
            has = { ...clusters.data, ...models.data, nodes: nodes.data.nodes, rules: rules.ok ? rules.data : null };
            return '';
        }

        async function refresh() {
            say('');
            const why = await load();
            if (why) inside.replaceChildren(h('p', { class: 'failed' }, why)); else show();
        }

        const box = h('section', { class: 'connections-admin cluster-admin card' }, h('h3', {}, 'Computers and model'), inside, status);
        box.refresh = refresh;
        return box;
    }

    const api = { advice, computersFor, fit, panel, steps };
    root.ClusterAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
