'use strict';
// =============================================================================
// FILE: launcher/app-keys.js
// PURPOSE:
//   Checks the Launcher's requests about application keys for the NODE's
//   local API (issue #178) before they reach the daemon. The daemon checks
//   them again (nettrades-node/internal/appkeys); this module keeps bad
//   input from the page out of the main process's calls.
//
//   - createBody turns the page's request {name, scopes, expiresInDays}
//     into the daemon's body {name, scopes, expires_at?}.
//   - validId accepts only key IDs in the daemon's format (16 hex
//     characters), so an ID can't change the request path.
//
//   The key itself never passes through here: the daemon returns it once,
//   and the main process hands it to the page without logging it.
// =============================================================================

const SCOPES = ['inference', 'models:read', 'agents'];
// Expiry choices offered by the page, in days; 0 means no expiry.
const EXPIRY_DAYS = [0, 30, 90, 365];
const ALLOWED_FIELDS = new Set(['name', 'scopes', 'expiresInDays']);

/**
 * Check a create request from the page.
 * @returns {{ok: true, body: object} | {ok: false, error: string}}
 */
function createBody(req, now = Date.now()) {
    if (!req || typeof req !== 'object' || Array.isArray(req)) {
        return { ok: false, error: 'the request must be an object' };
    }
    for (const k of Object.keys(req)) {
        if (!ALLOWED_FIELDS.has(k)) return { ok: false, error: `unknown field: ${k}` };
    }
    const name = typeof req.name === 'string' ? req.name.trim() : '';
    if (name.length < 1 || [...name].length > 64) {
        return { ok: false, error: 'a name needs 1 to 64 characters' };
    }
    // eslint-disable-next-line no-control-regex
    if (/[\u0000-\u001f\u007f]/.test(name)) {
        return { ok: false, error: "a name can't contain control characters" };
    }
    if (!Array.isArray(req.scopes) || req.scopes.length === 0) {
        return { ok: false, error: 'choose at least one permission' };
    }
    const scopes = [...new Set(req.scopes)];
    if (!scopes.every((s) => SCOPES.includes(s))) {
        return { ok: false, error: 'unknown permission' };
    }
    const days = req.expiresInDays === undefined ? 0 : req.expiresInDays;
    if (!EXPIRY_DAYS.includes(days)) {
        return { ok: false, error: 'choose an expiry from the list' };
    }
    const body = { name, scopes: SCOPES.filter((s) => scopes.includes(s)) };
    if (days > 0) body.expires_at = new Date(now + days * 86400000).toISOString();
    return { ok: true, body };
}

/** True for a key ID in the daemon's format: 16 lowercase hex characters. */
function validId(id) {
    return typeof id === 'string' && /^[0-9a-f]{16}$/.test(id);
}

module.exports = { createBody, validId, SCOPES, EXPIRY_DAYS };
