// =============================================================================
// FILE: launcher/coordinator-api.js
// PURPOSE:
//   One request from the main process to the Coordinator's API, with the
//   service key from the .env file, for the screens of an administrator:
//   enrolment-tokens.js, mode-control.js and cluster-control.js. The
//   Coordinator's change records say who used the Launcher (deps.person).
//
//   passOn() is for a panel that the admin console of the Coordinator has too
//   (model-rule.js): the panel asks for one of the requests on a short list,
//   and gets the Coordinator's answer as it is.
//
//   Who asks is the person who is signed in (sign-in.js), or this Launcher
//   with the Coordinator's key. The page never receives the key or a token. An error is a short message that never
//   repeats a request header: the Coordinator's own words, or the kind of
//   network failure.
//
//   Some steps need a recent sign-in (#571, RFC 9470). The Coordinator says so,
//   deps.confirm() asks the person, and the same request is sent once more.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { SignInError } = require('./sign-in');
const { needed } = require('./confirm-person');

const NO_ANSWER_AFTER_MS = 10_000;

// Why the Coordinator refuses, in its own words. FastAPI puts them in
// "detail": a text, or { error: text } from the routes that say more.
function reason(data) {
    const detail = data && data.detail;
    const said = detail && typeof detail === 'object' ? detail.error : detail;
    return typeof said === 'string' ? said.slice(0, 300) : '';
}

/** Whether this Launcher administers a Coordinator: it has its key, or somebody is signed in who may. */
const leads = (deps) => !!(deps.session ? deps.session.leads : deps.apiKey);

/** The headers that say who asks: this Launcher's key, and the person. */
function whoAsks({ apiKey, person }) {
    // A header holds only ASCII; a name can have any letters.
    return { 'X-API-Key': apiKey, ...(person && { 'X-NETTRADES-On-Behalf-Of': encodeURIComponent(person) }) };
}

/** The same for whoever asks, also somebody who is signed in. again: with a new token, because the last one was refused. */
const whoHeaders = async (deps, again = false) => (deps.session ? { Authorization: `Bearer ${await deps.session.token(again)}` } : whoAsks(deps));

/**
 * deps: { fetch, baseUrl, waitMs }, and who asks: { session }, somebody who
 * is signed in (sign-in.js), with { confirm }, which asks them to sign in
 * again: a promise of whether they did; or { apiKey, person }. waitMs is for a request
 * that takes longer than others, headers goes with it, and signal, an
 * AbortSignal, ends it early. body is sent as JSON, a Uint8Array as it is.
 * A promise of { ok: true, status, data }, or
 * { ok: false, error, status, data } where status and data are missing when
 * the Coordinator didn't answer.
 */
async function call(deps, method, path, body) {
    if (!deps.session && !deps.apiKey) return { ok: false, error: 'You are not signed in to your organisation. Settings, General has the button.' };
    const asItIs = body instanceof Uint8Array; // what is in a file
    const send = async (again) => {
        const who = await whoHeaders(deps, again);
        const tooLate = AbortSignal.timeout(deps.waitMs || NO_ANSWER_AFTER_MS);
        return deps.fetch(`${deps.baseUrl}${path}`, {
            method, signal: deps.signal ? AbortSignal.any([deps.signal, tooLate]) : tooLate,
            headers: { ...who, ...deps.headers, Accept: 'application/json', ...(body !== undefined && { 'Content-Type': asItIs ? 'application/octet-stream' : 'application/json' }) },
            ...(body !== undefined && { body: asItIs ? body : JSON.stringify(body) }),
        });
    };
    let resp;
    try {
        resp = await send(false);
        // A refused request did nothing, so it can be asked again, once.
        const tooOld = () => needed(resp.status, resp.headers && resp.headers.get('WWW-Authenticate'));
        if (deps.session && resp.status === 401 && !tooOld()) resp = await send(true);
        if (deps.session && deps.confirm && tooOld() && await deps.confirm()) resp = await send(false);
    } catch (e) {
        if (e instanceof SignInError) return { ok: false, error: `${e.message[0].toUpperCase()}${e.message.slice(1)}.` };
        const why = (e && (e.cause && e.cause.code)) || (e && e.name) || 'network error';
        return { ok: false, error: `The Coordinator can't be reached (${String(why).slice(0, 60)}).` };
    }
    let data = null;
    try {
        data = await resp.json();
    } catch (_) {
        data = null;
    }
    if (!resp.ok) {
        return { ok: false, status: resp.status, data, error: reason(data) || `The Coordinator answered HTTP ${resp.status}.` };
    }
    return { ok: true, status: resp.status, data };
}

// What passOn() passes on, and nothing else. The admin console has the same
// list (PASSED_ON in deploy/docker/nettrades-ui/app/admin.py).
const SCOPE = '(organisation|wsp_[0-9A-Z]{26})';
const FIELD = 'fld_[0-9A-Z]{26}';
const PERSON = 'prn_[0-9A-Z]{26}';
const WORKSPACE = 'wsp_[0-9A-Z]{26}';
const GROUP = 'grp_[0-9A-Z]{26}';
const INVITATION = 'inv_[0-9A-Z]{26}';
const PASSED_ON = Object.freeze([
    ['GET', 'recovery-kit'],
    ['GET', 'audit'],
    ['GET', 'egress'],
    ['GET', 'diagnosis'],
    ['POST', 'diagnosis/checks'],
    ['PUT', 'diagnosis/details'],
    ['GET', 'diagnosis/support-file'],
    ['POST', 'diagnosis/support-file'],
    ['DELETE', 'diagnosis/support-file'],
    ['GET', 'first-page'],
    ['PUT', 'first-page'],
    ['GET', 'settings'],
    ['PUT', 'settings/[a-z][a-z0-9_.]{2,99}'],
    ['GET', 'working-hours'],
    ['PUT', 'working-hours'],
    ['GET', 'working-hours/holidays'],
    ['GET', 'working-hours/holidays/[A-Z]{2}'],
    ['GET', 'identity/people'],
    ['GET', `identity/people/${PERSON}/erasure`],
    ['PUT', `identity/people/${PERSON}/roles`],
    ['POST', `identity/people/${PERSON}/(disable|enable|password|erasure)`],
    ['GET', 'identity/invitations'],
    ['POST', 'identity/invitations'],
    ['POST', `identity/invitations/${INVITATION}/(password|link|mail)`],
    ['DELETE', `identity/invitations/${INVITATION}`],
    ['GET', 'workspaces'],
    ['POST', 'workspaces'],
    ['PUT', `workspaces/${WORKSPACE}`],
    ['POST', `workspaces/${WORKSPACE}/(archive|restore)`],
    ['PUT', `workspaces/${WORKSPACE}/memory`],
    ['GET', `workspaces/${WORKSPACE}/(members|candidates)`],
    ['PUT', `workspaces/${WORKSPACE}/members/${PERSON}`],
    ['DELETE', `workspaces/${WORKSPACE}/members/${PERSON}`],
    ['GET', 'groups'],
    ['POST', 'groups'],
    ['PUT', `groups/${GROUP}`],
    ['DELETE', `groups/${GROUP}`],
    ['GET', `groups/${GROUP}/people`],
    ['PUT', `groups/${GROUP}/workspaces/${WORKSPACE}`],
    ['DELETE', `groups/${GROUP}/workspaces/${WORKSPACE}`],
    ['GET', `identity/people/${PERSON}/access`],
    ['PUT', `identity/people/${PERSON}/groups`],
    ['GET', 'identity/service-accounts'],
    ['POST', 'identity/service-accounts'],
    ['POST', `identity/service-accounts/${PERSON}/disable`],
    ['GET', 'application-keys'],
    ['POST', 'application-keys'],
    ['POST', 'application-keys/key_[0-9A-Z]{26}/revoke'],
    ['GET', 'governance/fairness'],
    ['GET', 'governance/fairness/results'],
    ['POST', 'governance/fairness/results'],
    ['GET', 'governance/fairness/results/[0-9]{1,18}'],
    ['PUT', 'governance/fairness/results/[0-9]{1,18}/decision'],
    ['GET', 'governance/fairness/sets/(built_in[.][a-z]{1,40}|fst_[0-9A-Z]{26})'],
    ['POST', 'governance/fairness/sets'],
    ['PUT', 'governance/fairness/sets/fst_[0-9A-Z]{26}'],
    ['DELETE', 'governance/fairness/sets/fst_[0-9A-Z]{26}'],
    ['GET', 'mail'],
    ['PUT', 'mail/(server|sender)'],
    ['DELETE', 'mail/server'],
    ['POST', 'mail/test'],
    ['GET', 'identity/providers'],
    ['PUT', 'identity/providers/(entra|google|oidc)(/state|/joining)?'],
    ['GET', 'identity/join-requests'],
    ['POST', 'identity/join-requests/decide'],
    ['DELETE', 'identity/providers/(entra|google|oidc)'],
    ['GET', 'connections'],
    ['POST', 'connections'],
    ['PUT', 'connections/[a-z0-9][a-z0-9-]{0,62}'],
    ['DELETE', 'connections/[a-z0-9][a-z0-9-]{0,62}'],
    ['PUT', 'connections/[a-z0-9][a-z0-9-]{0,62}/access'],
    ['POST', 'connections/[a-z0-9][a-z0-9-]{0,62}/test'],
    ['GET', 'connections/[a-z0-9][a-z0-9-]{0,62}/views'],
    ['GET', 'conversation-access'],
    ['POST', 'conversation-access'],
    ['DELETE', 'conversation-access/acs_[0-9A-Z]{26}'],
    ['GET', 'conversation-rules'],
    ['PUT', 'conversation-rules'],
    ['POST', 'conversation-rules/preview'],
    ['POST', 'conversation-rules/holds'],
    ['POST', 'conversation-rules/holds/hld_[0-9A-Z]{26}/(end|go-on)'],
    ['GET', 'nodes'],
    ['PUT', 'nodes/nd-[0-9a-f]{16}/answers'],
    ['GET', 'rpc-models'],
    ['GET', 'rpc-clusters'],
    ['POST', 'rpc-clusters'],
    ['PATCH', 'rpc-clusters/[0-9]{1,18}'],
    ['DELETE', 'rpc-clusters/[0-9]{1,18}'],
    ['PUT', 'rpc-clusters/[0-9]{1,18}/members'],
    ['GET', 'node-policy'],
    ['PUT', 'node-policy'],
    ['GET', 'backups'],
    ['POST', 'backups/orders'],
    ['DELETE', 'backups/orders'],
    ['GET', 'model-store'],
    ['POST', 'model-store/orders'],
    ['DELETE', 'model-store/orders'],
    ['GET', 'training'],
    ['POST', 'training/orders'],
    ['DELETE', 'training/orders'],
    ['POST', 'training/examples'],
    ['DELETE', 'training/examples/trx_[0-9a-f]{16}'],
    ['GET', 'training/experts'],
    ['POST', 'training/experts'],
    ['GET', 'training/records/[a-z0-9][a-z0-9._-]{0,62}'],
    ['GET', 'service-desk'],
    ['POST', 'service-desk/orders'],
    ['DELETE', 'service-desk/orders'],
    ['GET', 'api/wireguard/(screen|owners)'],
    ['POST', 'api/wireguard/users'],
    ['DELETE', 'api/wireguard/users/wgp_[0-9A-Z]{26}'],
    ['GET', 'updates'],
    ['PUT', 'updates/settings'],
    ['PUT', 'updates/approval'],
    ['DELETE', 'updates/approval'],
    ['POST', 'updates/requests'],
    ['GET', 'usage'],
    ['GET', 'usage/requests'],
    ['GET', 'ratings/models'],
    ['GET', 'ratings/examples'],
    ['GET', 'ratings/sessions'],
    ['GET', 'review-fields/overview'],
    ['POST', 'review-fields'],
    ['PUT', `review-fields/${FIELD}`],
    ['DELETE', `review-fields/${FIELD}`],
    ['GET', `review-fields/${FIELD}/reviewers`],
    ['PUT', `review-fields/${FIELD}/reviewers/${PERSON}`],
    ['DELETE', `review-fields/${FIELD}/reviewers/${PERSON}`],
    ['GET', 'jobs'],
    ['PUT', 'jobs/[a-z][a-z0-9_.]{2,63}'],
    ['POST', 'jobs/[a-z][a-z0-9_.]{2,63}/run'],
    ['GET', 'model-rules'],
    ['GET', 'model-rules/changes'],
    ['PUT', `model-rules/${SCOPE}`],
    ['DELETE', `model-rules/${SCOPE}`],
    ['GET', 'router-policy'],
    ['PUT', 'router-policy'],
    ['GET', 'inference/engines'],
    ['POST', 'inference/route-preview'],
]);

// What somebody who is signed in asks for themselves: their own keys
// (KeysAdmin.mine, #369) and their workflows (workflows-admin.js, #977). In the
// web interface they are on the lists of the pages /keys and /workflows
// (app/keys.py and app/workflows.py in deploy/docker/nettrades-ui). The service
// key is nobody.
const ASSISTANT = 'ast_[0-9A-Z]{26}';
const OWN = Object.freeze([
    ['GET', 'identity/me'],
    ['GET', 'my-connections'],
    ['PUT', 'my-connections/[a-z0-9][a-z0-9-]{0,62}'],
    ['DELETE', 'my-connections/[a-z0-9][a-z0-9-]{0,62}'],
    ['GET', 'connected-changes'],
    ['GET', 'v1/models'],
    ['GET', 'studio/assistants'],
    ['DELETE', `studio/assistants/${ASSISTANT}`],
    ['PUT', `studio/assistants/${ASSISTANT}/sharing`],
    ['GET', `studio/assistants/${ASSISTANT}/versions`],
    ['GET', 'studio/workflows/steps'],
    ['POST', 'studio/workflows/check'],
    ['GET', 'studio/workflows'],
    ['POST', 'studio/workflows'],
    ['GET', `studio/workflows/${ASSISTANT}`],
    ['PUT', `studio/workflows/${ASSISTANT}`],
    ['POST', `studio/workflows/${ASSISTANT}/(publish|runs)`],
    ['GET', 'studio/workflow-runs'],
    ['GET', 'studio/workflow-runs/wfr_[0-9A-Z]{26}'],
    ['POST', 'studio/workflow-runs/wfr_[0-9A-Z]{26}/stop'],
]);

/** A request of the page, { method, path, body, workspace }: the Coordinator's answer, as call() gives it. workspace: the one that it is about. */
async function passOn(deps, { method, path, body, workspace } = {}) {
    // The address as the Coordinator will read it: "/a/../b" is "/b" here too,
    // and "//elsewhere/b" is on another computer.
    const url = URL.parse(String(path), 'http://coordinator');
    const isOn = (list) => !!url && url.origin === 'http://coordinator' && list.some(([m, p]) => m === method && new RegExp(`^/${p}$`).test(url.pathname));
    if (!deps.session && isOn(OWN)) return { ok: false, error: 'This belongs to a person. Sign in to your organisation first: Settings, General has the button.' };
    if (!isOn([...PASSED_ON, ...OWN])) return { ok: false, error: 'The Launcher does not pass this request on.' };
    // A change of a cluster waits for the Coordinator's look at its engine.
    const waitMs = url.pathname.startsWith('/rpc-clusters/') ? 30_000 : deps.waitMs;
    const headers = new RegExp(`^${WORKSPACE}$`).test(workspace) ? { ...deps.headers, 'X-NETTRADES-Workspace': workspace } : deps.headers;
    return call({ ...deps, waitMs, headers }, method, url.pathname + url.search, body);
}

module.exports = { call, passOn, whoAsks, whoHeaders, leads };
