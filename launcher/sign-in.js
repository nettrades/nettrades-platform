// =============================================================================
// FILE: launcher/sign-in.js
// PURPOSE:
//   Signs a person in to their organisation's Coordinator through its
//   Keycloak, as a native program does it (#377, ADR-034, RFC 8252): the
//   authorisation code flow with PKCE, in the person's own browser. The
//   Launcher never sees a password.
//
//     1. The Coordinator says where people sign in (RFC 9728).
//     2. The browser opens there. It comes back to a port of this computer
//        that is open only for this sign-in, with a code.
//     3. The code is exchanged for tokens: one for five minutes, kept in
//        memory, and one that renews it, which can be used once and is
//        handed to keep() each time.
//     4. The Coordinator says who the person is and what their roles are.
//
//   It has no Electron imports. What it needs is given to it: fetch, the
//   browser, the store. main/sign-in.js does that.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const crypto = require('node:crypto');
const http = require('node:http');

const CLIENT = 'nettrades-launcher';
const SCOPE = 'openid email profile offline_access'; // the last: stay signed in
const WAIT_MS = 5 * 60_000;     // for the person in the browser
const ANSWER_MS = 15_000;       // for each request
const RENEW_BEFORE_MS = 45_000;
// Who sees the screens of the organisation, as in the admin console.
const CONSOLE_ROLES = ['owner', 'admin', 'operator', 'auditor'];

/** Something a person can read and act on. ended: they have to sign in again. */
class SignInError extends Error {
    constructor(message, ended = false) { super(message); this.ended = ended; }
}

const random = () => crypto.randomBytes(32).toString('base64url');
const sha256 = (text) => crypto.createHash('sha256').update(text).digest('base64url');
const same = (a, b) => typeof a === 'string' && crypto.timingSafeEqual(crypto.createHash('sha256').update(a).digest(), crypto.createHash('sha256').update(b).digest());

/** A URL that tokens may be sent to: https, or this computer. */
function safeUrl(value) {
    let u;
    try { u = new URL(value); } catch (_) { return null; }
    if (u.username || u.password || u.hash) return null;
    const here = u.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(u.hostname);
    return u.protocol === 'https:' || here ? u : null;
}

async function json(fetch, url, init = {}) {
    let r;
    try {
        r = await fetch(url, { ...init, redirect: 'error', signal: AbortSignal.timeout(ANSWER_MS) });
    } catch (e) {
        const why = (e.cause && e.cause.code) || e.name;
        throw new SignInError(`${new URL(url).host} can't be reached (${String(why).slice(0, 60)})`);
    }
    const data = await r.json().catch(() => null);
    return { ok: r.ok, status: r.status, data: data && typeof data === 'object' ? data : {} };
}

/** Where the people of this Coordinator sign in. web: the address they open in a browser. */
async function discover(fetch, web) {
    const base = `${web.replace(/\/+$/, '')}/api`;
    const about = await json(fetch, `${base}/.well-known/oauth-protected-resource`);
    if (!about.ok) throw new SignInError(about.status === 404 ? 'sign-in is not set up at this address. Is it the one that you open in the browser?' : `the Coordinator answered HTTP ${about.status}`);
    // Its own name for itself: an answer that was meant for another address isn't used.
    if (about.data.resource !== base) throw new SignInError(`this Coordinator calls itself ${String(about.data.resource).slice(0, 200).replace(/\/api$/, '')}. Use that address`);
    const issuer = Array.isArray(about.data.authorization_servers) ? about.data.authorization_servers[0] : '';
    const at = safeUrl(issuer);
    if (!at) throw new SignInError('the address of the sign-in page is not a safe one');
    const found = await json(fetch, `${issuer.replace(/\/+$/, '')}/.well-known/openid-configuration`);
    if (!found.ok) throw new SignInError(`the sign-in page answered HTTP ${found.status}`);
    const { data } = found;
    const parts = { authorize: data.authorization_endpoint, token: data.token_endpoint, revoke: data.revocation_endpoint };
    const good = data.issuer === issuer && Object.values(parts).every((p) => { const u = safeUrl(p); return u && u.origin === at.origin; });
    if (!good) throw new SignInError('the sign-in page describes itself wrongly');
    return { base, issuer, ...parts, namesItself: data.authorization_response_iss_parameter_supported === true };
}

const PAGE = (title, text) => `<!doctype html><html lang="en"><meta charset="utf-8"><title>${title}</title><body style="font:16px system-ui;margin:4rem auto;max-width:30rem"><h1 style="font-size:1.4rem">${title}</h1><p>${text}</p></body></html>`;

/**
 * Opens a port of this computer for one answer of the browser. Resolves with
 * { redirect, code: a promise, close }. What isn't this sign-in's answer is
 * refused and doesn't end the wait.
 */
function listen({ state, issuer, namesItself, waitMs = WAIT_MS }) {
    return new Promise((resolve, reject) => {
        let answered;
        const code = new Promise((yes, no) => { answered = { yes, no }; });
        code.catch(() => {}); // whoever waits for it hears of it
        let done = false;
        let timer = null;
        const server = http.createServer((req, res) => {
            const say = (status, title, text) => {
                res.writeHead(status, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'", Connection: 'close' });
                res.end(PAGE(title, text));
            };
            let url;
            try { url = new URL(req.url, 'http://127.0.0.1'); } catch (_) { say(400, 'Not found', ''); return; }
            if (req.method !== 'GET' || url.pathname !== '/callback') { say(404, 'Not found', ''); return; }
            const one = (name) => (url.searchParams.getAll(name).length === 1 ? url.searchParams.get(name) : null);
            const from = one('iss');
            if (done || !same(one('state'), state) || (from === null ? namesItself : from !== issuer)) {
                say(400, 'This is not the sign-in that the Launcher waits for', 'Go back to the Launcher and begin again.');
                return;
            }
            done = true;
            const got = one('code');
            if (got && one('error') === null) {
                say(200, 'You can go back to the Launcher', 'You can close this page.');
                answered.yes(got);
            } else {
                say(400, 'You are not signed in', 'Go back to the Launcher and try again.');
                answered.no(new SignInError(one('error') === 'access_denied' ? 'it was cancelled in the browser' : 'the sign-in page refused it'));
            }
            close();
        });
        function close(why) {
            clearTimeout(timer);
            server.close();
            if (!done) { done = true; answered.no(new SignInError(why || 'it was cancelled')); }
        }
        server.on('error', (e) => reject(new SignInError(`no port of this computer can be opened (${e.code})`)));
        server.listen(0, '127.0.0.1', () => {
            timer = setTimeout(() => close('nobody signed in within five minutes'), waitMs);
            resolve({ redirect: `http://127.0.0.1:${server.address().port}/callback`, code, close });
        });
    });
}

/** What an ID token says. It came straight from the server that made it, over TLS, so its signature isn't needed (OpenID Connect Core 3.1.3.7, 6). */
function claimsOf(token) {
    try { return JSON.parse(Buffer.from(String(token).split('.')[1], 'base64url').toString('utf8')); } catch (_) { return {}; }
}

/** One person, signed in to one Coordinator. */
class Session {
    /**
     * place: what discover() found; keep(refreshToken, person): stores what
     * the next start needs, before the token is used; ended(): the person has
     * to sign in again.
     */
    constructor({ fetch, place, refresh = '', person = null, keep = () => {}, ended = () => {}, now = Date.now }) {
        Object.assign(this, { fetch, place, person, keep, ended, now });
        this._refresh = refresh;
        this._access = '';
        this._until = 0;
        this._renewing = null;
        this._over = false;
    }

    get base() { return this.place.base; }

    /** Whether the person sees the screens of the organisation. */
    get leads() { return !!this.person && this.person.roles.some((r) => CONSOLE_ROLES.includes(r)); }

    async _tokens(grant) {
        const r = await json(this.fetch, this.place.token, {
            method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
            body: new URLSearchParams({ ...grant, client_id: CLIENT }).toString(),
        });
        const { access_token: access, refresh_token: refresh, expires_in: seconds } = r.data;
        if (r.ok && access && refresh && seconds > 0) {
            if (this._over) throw new SignInError('you are signed out', true);
            this._refresh = refresh; // the one before can't be used again
            this._access = access;
            this._until = this.now() + seconds * 1000;
            this.keep(refresh, this.person);
            return r.data;
        }
        if (r.data.error === 'invalid_grant') throw new SignInError('your sign-in has ended. Sign in again', true);
        throw new SignInError(`the sign-in page answered HTTP ${r.status}`);
    }

    /** Who this is, from the Coordinator, which knows the roles. */
    async _who() {
        const r = await json(this.fetch, `${this.base}/identity/me`, { headers: { Authorization: `Bearer ${this._access}` } });
        if (r.status === 401 || r.status === 403) {
            // It says so when the person has to pass their organisation's own sign-in (again),
            // or has asked to join.
            const why = r.data && /^(Sign in again: |Use the sign-in of |Your request to join waits )/.test(r.data.detail) && r.data.detail;
            if (why) throw new SignInError(why[0].toLowerCase() + why.slice(1), true);
        }
        if (r.status === 401 || r.status === 403) throw new SignInError('your account is not invited to this Coordinator. Ask an administrator for an invitation to your e-mail address', true);
        if (!r.ok || !Array.isArray(r.data.roles)) throw new SignInError(`the Coordinator answered HTTP ${r.status}`);
        const { principal_id: id, display_name: name, email, roles } = r.data;
        this.person = { id: String(id), name: String(name || email || id), email: String(email || ''), roles: roles.map(String) };
        this.keep(this._refresh, this.person);
    }

    /**
     * The access token, a new one shortly before it ends or when it was
     * refused (again). However many ask at once, one request renews it. A
     * role that was taken away counts with the next one.
     */
    async token(again = false) {
        if (this._over) throw new SignInError('you are signed out', true);
        if (this._renewing) return this._renewing;
        if (!again && this._access && this.now() < this._until - RENEW_BEFORE_MS) return this._access;
        this._renewing = (async () => {
            try {
                await this._tokens({ grant_type: 'refresh_token', refresh_token: this._refresh });
                await this._who();
                return this._access;
            } catch (e) {
                if (e.ended && !this._over) { this._over = true; this.ended(e.message); }
                throw e;
            } finally {
                this._renewing = null;
            }
        })();
        return this._renewing;
    }

    /**
     * The same person signs in again, before a step that needs a recent
     * sign-in (#571). This session goes on with the new tokens; whoever holds
     * it needs no other one. Until then, and when it fails, it stays as it is.
     */
    async again({ open, signal, waitMs }) {
        const { person } = this;
        const next = await signIn({ fetch: this.fetch, web: this.base.replace(/\/api$/, ''), open, signal, waitMs, now: this.now, askAgain: true, hint: person && person.email });
        if (this._renewing) await this._renewing.catch(() => {});
        if (this._over || !person || next.person.id !== person.id) {
            await next.signOut();
            throw this._over ? new SignInError('you are signed out', true) : new SignInError(`that is the account of ${next.person.name}. Sign in with your own`);
        }
        const before = new Session({ fetch: this.fetch, place: this.place, refresh: this._refresh });
        // Keycloak goes on with the same session where the browser still had it.
        const another = claimsOf(this._access).sid !== claimsOf(next._access).sid;
        for (const part of ['person', '_refresh', '_access', '_until']) this[part] = next[part];
        this.keep(this._refresh, this.person);
        if (another) await before.signOut();
    }

    /** Ends it here at once, and at Keycloak if that can be reached: whether it could. */
    async signOut() {
        this._over = true;
        const token = this._refresh;
        this._refresh = '';
        this._access = '';
        try {
            return (await json(this.fetch, this.place.revoke, {
                method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                body: new URLSearchParams({ client_id: CLIENT, token, token_type_hint: 'refresh_token' }).toString(),
            })).ok;
        } catch (_) {
            return false;
        }
    }
}

/**
 * Signs somebody in. open(url) shows the page in the browser; signal ends the
 * wait; askAgain: Keycloak asks for the password also when the browser is
 * still signed in there, and hint is the e-mail address that is filled in;
 * onPlace(place): what discover() found. Resolves with a Session; throws a SignInError.
 */
async function signIn({ fetch, web, open, signal, askAgain = false, hint, waitMs, keep = () => {}, onPlace = () => {}, ended, now }) {
    const place = await discover(fetch, web);
    onPlace(place);
    const [state, nonce, verifier] = [random(), random(), random()];
    const port = await listen({ state, issuer: place.issuer, namesItself: place.namesItself, waitMs });
    const cancel = () => port.close();
    if (signal) signal.addEventListener('abort', cancel);
    try {
        if (signal && signal.aborted) cancel();
        const url = new URL(place.authorize);
        for (const [k, v] of Object.entries({
            response_type: 'code', client_id: CLIENT, redirect_uri: port.redirect, scope: SCOPE, state, nonce,
            code_challenge: sha256(verifier), code_challenge_method: 'S256', ...(askAgain && { prompt: 'login' }), ...(hint && { login_hint: hint }),
        })) url.searchParams.set(k, v);
        await open(url.href);
        const code = await port.code;
        let kept = null; // only somebody whom the Coordinator knows is remembered
        const session = new Session({ fetch, place, now, ended, keep: (...what) => { kept = what; } });
        const { id_token: idToken } = await session._tokens({ grant_type: 'authorization_code', code, redirect_uri: port.redirect, code_verifier: verifier });
        const claims = claimsOf(idToken);
        const good = claims.iss === place.issuer && [claims.aud].flat().includes(CLIENT) && same(claims.nonce, nonce);
        try {
            if (!good) throw new SignInError('the answer of the sign-in page belongs to another sign-in');
            await session._who();
        } catch (e) {
            await session.signOut();
            throw e;
        }
        session.keep = keep;
        session.keep(...kept);
        return session;
    } finally {
        if (signal) signal.removeEventListener('abort', cancel);
        port.close();
    }
}

module.exports = { signIn, discover, Session, SignInError, CLIENT, CONSOLE_ROLES };
