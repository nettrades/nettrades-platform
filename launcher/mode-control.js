// =============================================================================
// FILE: launcher/mode-control.js
// PURPOSE:
//   Reads and changes the operational mode for the three buttons of the page
//   (mode-switch.js, #428), in the main process:
//
//     organisation  the mode of the Coordinator this Launcher administers
//                   (its service key is in the .env file)
//     computer      the limit of the NODE on this computer
//
//   The page only says which button was pressed. Here the mode in force is
//   read again, and before a looser one the administrator is asked in a
//   dialog of this process, so nothing in the page can loosen the mode
//   without a person's answer. The Coordinator refuses the change when the
//   mode is no longer the one the question was about.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { call } = require('./coordinator-api');
const { fromCoordinator, fromNode, question } = require('./mode-switch');
const { policyView } = require('./policy-view');

const PATH = '/operational-mode';
// What the page may see of the Coordinator's answer.
const SHOWN = ['mode', 'changed_by', 'changed_by_name', 'changed_at', 'connected'];

const shown = (data) => Object.fromEntries(SHOWN.filter((k) => data && data[k] !== undefined).map((k) => [k, data[k]]));

async function readOrganisation(deps) {
    const r = await call(deps.coordinator, 'GET', PATH);
    if (r.ok) return { success: true, scope: 'organisation', data: shown(r.data) };
    const error = r.status === 404 ? 'This Coordinator is too old to show its mode here. Update it first.' : r.error;
    return { success: false, scope: 'organisation', error };
}

/**
 * The mode for the Dashboard: the organisation's when this Launcher has the
 * Coordinator's service key, otherwise this computer's.
 * deps: { coordinator: { fetch, baseUrl, apiKey }, node: { policyGet, policySet },
 *         ask(question), person, log }
 */
async function readMode(deps) {
    return deps.coordinator.apiKey ? readOrganisation(deps) : { ...(await deps.node.policyGet()), scope: 'computer' };
}

/** What the page's button asks for: { scope, mode }. */
async function changeMode(deps, req) {
    const { scope, mode } = req || {};
    if (scope !== 'organisation' && scope !== 'computer') return { success: false, error: 'unknown scope' };
    if (!['sovereign', 'hybrid', 'cloud'].includes(mode)) return { success: false, error: 'unknown mode' };
    const v = scope === 'organisation'
        ? fromCoordinator(await readOrganisation(deps))
        : fromNode(policyView(await deps.node.policyGet()));
    if (!v.ok) return { success: false, error: v.error };
    const to = v.modes.find((m) => m.value === mode);
    if (to.locked) return { success: false, error: `${to.note}: ${to.name} is not allowed on this computer.` };
    const q = question(v, mode);
    if (q && !(await deps.ask(q))) return { success: false, cancelled: true };
    if (scope === 'computer') return deps.node.policySet({ operational_mode: to.send });

    const r = await call(deps.coordinator, 'PUT', PATH, { mode, previous_mode: v.mode, on_behalf_of: deps.person || undefined });
    if (r.ok) {
        deps.log(`Operational mode of the organisation: ${v.mode} -> ${mode}`);
        return { success: true, data: shown(r.data) };
    }
    const now = r.data && r.data.detail && typeof r.data.detail.name === 'string' ? r.data.detail.name.slice(0, 40) : '';
    if (r.status === 409 && now) return { success: false, error: `someone changed the mode in the meantime. It is now ${now}.` };
    if (r.status === 503 && now) return { success: false, error: `the Coordinator could not save it. The mode is still ${now}.` };
    return { success: false, error: r.error };
}

module.exports = { readMode, changeMode };
