'use strict';
// =============================================================================
// FILE: launcher/enrolment-tokens.js
// PURPOSE:
//   The Tokens tab on a Coordinator (#337): single-use enrolment tokens with
//   which a NODE, such as a GPU worker, joins this Coordinator (ADR-034
//   decision 9, #162). They replace the Odoo registration tokens, which no
//   installer uses since GPU workers enrol with the Coordinator (#322).
//
//   Every call to the Coordinator is made here, in the main process, with
//   the service key from the .env file. The page never receives the key:
//   the results hold only what the Coordinator answered, and an error is a
//   short message that never repeats a request header.
//
//   The token itself:
//     - The Coordinator returns it once, when it is made; only its hash is
//       stored there. With the NODE TLS address set up it also returns the
//       join token (the token and the Coordinator's NODE authority in one
//       string, which `nettrades-node enrol` and install-spoke.sh take) and
//       the authority's fingerprint (ca_pin), for the administrator to
//       compare with the one the NODE prints.
//     - It is shown once on the page, so the administrator can copy it,
//       and kept in this process's memory (TokenVault) for a few minutes so
//       "Save to file" can write it. The page asks for the file by the
//       token's id, never by the token: the token is never in an IPC
//       argument, so nothing the page sends can carry it.
//     - It is never logged. Log lines name the token by its id and role.
//     - The file is new (an existing file is never overwritten, as
//       scripts/configure-hub-for-spokes.sh does), readable only by its
//       owner (0600), and holds the token and a newline.
//
//   Revoking: an open token (not used, expired or revoked) can be revoked,
//   so no NODE can enrol with it (POST /nodes/enrolment-tokens/{id}/revoke).
//   A NODE that already joined is revoked from the NODEs list instead.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

// The roles the Coordinator accepts (src/core/node_enrolment.py ROLES), with
// the names the tab shows.
const ROLES = Object.freeze({
    rpc_worker: 'GPU worker',
    inference_server: 'Inference NODE',
});

// How long a token can be used, in seconds: the tab's choices. The
// Coordinator allows at most 7 days (TOKEN_TTL_MAX_SECONDS).
const TTL_CHOICES = Object.freeze([3600, 24 * 3600, 7 * 24 * 3600]);
const TTL_DEFAULT = 24 * 3600;

// How long a new token stays in memory for "Save to file".
const VAULT_KEEP_MS = 10 * 60 * 1000;

// The shapes of what the Coordinator returns. A token is 43 base64url
// characters; a join token "nte2.<token>.<authority>" (node_tls.py).
const PLAIN_TOKEN_RE = /^[A-Za-z0-9_-]{20,128}$/;
const JOIN_TOKEN_RE = /^nte2\.[A-Za-z0-9_-]{20,128}\.[A-Za-z0-9_-]{100,8192}$/;
const PIN_RE = /^sha256:[0-9a-f]{64}$/;

// The fields of a listed token the page may see (src/core/node_enrolment.py
// list_tokens). Anything else the Coordinator might add is dropped.
const LISTED_FIELDS = Object.freeze([
    'id', 'role', 'created_by', 'created_at', 'expires_at', 'used_at',
    'used_by_node_key', 'revoked_at', 'revoked_by', 'state',
]);

// validId returns a token id as a positive integer, or null.
function validId(id) {
    const n = typeof id === 'number' ? id : (typeof id === 'string' && /^[0-9]{1,15}$/.test(id) ? Number(id) : NaN);
    return Number.isSafeInteger(n) && n > 0 ? n : null;
}

// validateCreate checks the tab's choices. Returns { role, ttl_seconds } or
// { error }.
function validateCreate(opts) {
    const role = (opts && opts.role) || 'rpc_worker';
    const ttl = opts && opts.ttlSeconds !== undefined ? Number(opts.ttlSeconds) : TTL_DEFAULT;
    if (!Object.prototype.hasOwnProperty.call(ROLES, role)) {
        return { error: `Unknown role. Choose one of: ${Object.values(ROLES).join(', ')}.` };
    }
    if (!TTL_CHOICES.includes(ttl)) {
        return { error: 'Choose how long the token can be used: 1 hour, 24 hours or 7 days.' };
    }
    return { role, ttl_seconds: ttl };
}

// TokenVault keeps new tokens in memory, by id, for a few minutes.
class TokenVault {
    constructor({ now = Date.now, keepMs = VAULT_KEEP_MS } = {}) {
        this._now = now;
        this._keepMs = keepMs;
        this._items = new Map();
    }

    put(id, secret) {
        this._sweep();
        this._items.set(id, { secret, until: this._now() + this._keepMs });
    }

    // get returns the token, or null once it has been forgotten or is too old.
    get(id) {
        this._sweep();
        const item = this._items.get(id);
        return item ? item.secret : null;
    }

    forget(id) {
        this._items.delete(id);
    }

    size() {
        this._sweep();
        return this._items.size;
    }

    _sweep() {
        const now = this._now();
        for (const [id, item] of this._items) {
            if (item.until <= now) this._items.delete(id);
        }
    }
}

// call makes one request to the Coordinator's API. deps: { fetch, baseUrl,
// apiKey }. Returns { ok, status, data } or { ok: false, error }. The error
// never holds the key: it is the Coordinator's own message, or the kind of
// network failure.
async function call(deps, method, path, body) {
    if (!deps.apiKey) {
        return { ok: false, error: 'The Coordinator\'s service key is not set (LANGGRAPH_API_KEY in the .env file).' };
    }
    const headers = { 'X-API-Key': deps.apiKey, Accept: 'application/json' };
    const init = { method, headers };
    if (body !== undefined) {
        headers['Content-Type'] = 'application/json';
        init.body = JSON.stringify(body);
    }
    let resp;
    try {
        resp = await deps.fetch(`${deps.baseUrl}${path}`, init);
    } catch (e) {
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
        const detail = data && typeof data.detail === 'string' ? data.detail.slice(0, 300) : '';
        return { ok: false, status: resp.status, error: detail || `The Coordinator answered HTTP ${resp.status}.` };
    }
    return { ok: true, status: resp.status, data };
}

// listTokens: the open tokens, or with includeClosed every one.
async function listTokens(deps, opts) {
    const all = Boolean(opts && opts.includeClosed);
    const r = await call(deps, 'GET', `/nodes/enrolment-tokens${all ? '?include_closed=true' : ''}`);
    if (!r.ok) return { success: false, error: r.error, tokens: [] };
    const rows = Array.isArray(r.data && r.data.tokens) ? r.data.tokens : [];
    const tokens = rows.map((row) => {
        const out = {};
        for (const k of LISTED_FIELDS) out[k] = row && row[k] !== undefined ? row[k] : null;
        return out;
    }).filter((t) => validId(t.id) !== null);
    return { success: true, tokens };
}

// createToken makes a token and keeps it in the vault for "Save to file".
// Returns it once, for the page to show.
async function createToken(deps, opts) {
    const v = validateCreate(opts);
    if (v.error) return { success: false, error: v.error };
    const r = await call(deps, 'POST', '/nodes/enrolment-tokens', { role: v.role, ttl_seconds: v.ttl_seconds });
    if (!r.ok) return { success: false, error: r.error };
    const d = r.data || {};
    const id = validId(d.id);
    const join = typeof d.join_token === 'string' && JOIN_TOKEN_RE.test(d.join_token) ? d.join_token : null;
    const plain = typeof d.token === 'string' && PLAIN_TOKEN_RE.test(d.token) ? d.token : null;
    if (id === null || (!join && !plain)) {
        return { success: false, error: 'The Coordinator\'s answer was not a token. Is it up to date?' };
    }
    const secret = join || plain;
    deps.vault.put(id, secret);
    if (deps.logf) deps.logf(`Enrolment token ${id} (${v.role}) created; expires ${String(d.expires_at).slice(0, 40)}`);
    return {
        success: true,
        id,
        role: v.role,
        expires_at: typeof d.expires_at === 'string' ? d.expires_at : null,
        // join: for a NODE on another computer (install-spoke.sh
        // --token-file, `nettrades-node enrol`). plain: the Coordinator has
        // no NODE TLS address, so only a NODE on this computer can use it.
        kind: join ? 'join' : 'plain',
        token: secret,
        ca_pin: typeof d.ca_pin === 'string' && PIN_RE.test(d.ca_pin) ? d.ca_pin : null,
    };
}

// revokeToken revokes an open token and forgets it here.
async function revokeToken(deps, id) {
    const n = validId(id);
    if (n === null) return { success: false, error: 'Unknown token.' };
    const r = await call(deps, 'POST', `/nodes/enrolment-tokens/${n}/revoke`);
    deps.vault.forget(n);
    if (!r.ok) {
        if (r.status === 404) return { success: false, error: 'This token is no longer open: it was used, it expired, or it was revoked already.' };
        return { success: false, error: r.error };
    }
    if (deps.logf) deps.logf(`Enrolment token ${n} revoked`);
    return { success: true, id: n };
}

// saveTokenFile writes the token with this id to filePath: a new file,
// mode 0600. deps: { vault, fs }. The token is forgotten once it is saved.
function saveTokenFile(deps, id, filePath) {
    const n = validId(id);
    if (n === null) return { success: false, error: 'Unknown token.' };
    const secret = deps.vault.get(n);
    if (!secret) {
        return { success: false, error: 'This token is no longer kept here. Create a new one (and revoke this one if it was not saved).' };
    }
    if (typeof filePath !== 'string' || filePath === '') return { success: false, error: 'No file chosen.' };
    try {
        // wx: refuse a file that exists, so nothing is overwritten.
        deps.fs.writeFileSync(filePath, `${secret}\n`, { mode: 0o600, flag: 'wx' });
        // The mode above is masked by the umask; set it exactly.
        deps.fs.chmodSync(filePath, 0o600);
    } catch (e) {
        if (e && e.code === 'EEXIST') return { success: false, error: 'That file exists already. Choose a new name.' };
        return { success: false, error: `The file can't be written (${String((e && e.code) || 'error')}).` };
    }
    deps.vault.forget(n);
    if (deps.logf) deps.logf(`Enrolment token ${n} saved to a file`);
    return { success: true };
}

module.exports = {
    ROLES,
    TTL_CHOICES,
    TTL_DEFAULT,
    VAULT_KEEP_MS,
    LISTED_FIELDS,
    TokenVault,
    validId,
    validateCreate,
    listTokens,
    createToken,
    revokeToken,
    saveTokenFile,
};
