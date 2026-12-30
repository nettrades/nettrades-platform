// =============================================================================
// FILE: launcher/main/sign-in.js
// PURPOSE:
//   Who is signed in to the organisation's Coordinator in this Launcher
//   (#377). sign-in.js does the work; this file gives it the browser, and the
//   computer's keychain (Electron's safeStorage), with which what renews the
//   sign-in is encrypted before it is stored. Where a computer has no
//   keychain, nothing is stored and the person signs in again after each
//   start. The page learns who it is, never a token.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { safeStorage, shell } = require('electron');
const { signIn, Session } = require('../sign-in');
const { registerSafe, getWindow, send, logInfo, logError } = require('./context');
const { readConfig, changeConfig } = require('./config');
const { currentServerUrl, chooseServerUrl } = require('./server-address');

let session;        // undefined: not looked yet; null: nobody
let waiting = null; // the AbortController of a sign-in in the browser
const CONFIRM_MS = 10 * 60_000;
let confirming = null; // { asked: a promise, end } while the page asks "Confirm that it's you"
let ended = '';     // why somebody has to sign in again

/** Whether the computer has a keychain. On Linux, Electron also offers one that protects nothing. */
function hasKeychain() {
    if (!safeStorage.isEncryptionAvailable()) return false;
    return process.platform !== 'linux' || !['basic_text', 'unknown'].includes(safeStorage.getSelectedStorageBackend());
}

function forget(more = {}) { changeConfig({ signIn: { askAgain: true, ...more } }); }

function keepAs(place) {
    return (refresh, person) => {
        const sealed = hasKeychain() ? safeStorage.encryptString(refresh).toString('base64') : '';
        changeConfig({ signIn: sealed ? { place, person, sealed } : { askAgain: true } });
    };
}

function onEnded(why) {
    session = null;
    ended = why;
    forget();
    logInfo(`[sign-in] ended: ${why}`);
    send('sign-in', state());
}

/** Who is signed in: a Session of sign-in.js, or null. */
function current() {
    if (session !== undefined) return session;
    session = null;
    try {
        const { place, person, sealed } = readConfig().signIn || {};
        if (sealed && hasKeychain()) {
            const refresh = safeStorage.decryptString(Buffer.from(sealed, 'base64'));
            session = new Session({ fetch, place, person, refresh, keep: keepAs(place), ended: onEnded });
        }
    } catch (e) {
        // The keychain is another one now, or the file was changed by hand.
        logError(`[sign-in] what was stored can't be read: ${e.message}`);
        ended = 'what this computer stored of your sign-in can\'t be read. Sign in again';
        forget();
    }
    return session;
}

/** What the page may know. */
function state() {
    const s = current();
    return {
        success: true, address: currentServerUrl(), waiting: !!waiting, ended,
        person: s && s.person ? { ...s.person, leads: s.leads } : null,
        organisation: s ? new URL(s.base).host : '', remembered: hasKeychain(),
    };
}

registerSafe('sign-in-state', () => state());

registerSafe('sign-in-begin', async (_evt, address) => {
    if (waiting) return { success: false, error: 'a sign-in is open in the browser already' };
    const chosen = await chooseServerUrl(address);
    if (!chosen.success) return chosen;
    if (current()) await signOut();
    waiting = new AbortController();
    try {
        const { askAgain = false } = readConfig().signIn || {};
        let place = null;
        const next = await signIn({
            fetch, web: currentServerUrl(), signal: waiting.signal, askAgain, ended: onEnded,
            open: (url) => shell.openExternal(url),
            onPlace: (p) => { place = p; },
            keep: (...what) => keepAs(place)(...what),
        });
        session = next;
        ended = '';
        logInfo(`[sign-in] ${next.person.id} at ${new URL(next.base).host}`);
        return state();
    } catch (e) {
        // Perhaps with the wrong account: the browser asks for one next time.
        forget();
        logInfo(`[sign-in] not signed in: ${e.message}`);
        return { success: false, error: e.message };
    } finally {
        waiting = null;
    }
});

registerSafe('sign-in-cancel', () => { if (waiting) waiting.abort(); return { success: true }; });

async function signOut() {
    const s = current();
    session = null;
    ended = '';
    forget();
    const told = s ? await s.signOut() : true;
    if (!told) logInfo('[sign-in] signed out here; the Coordinator could not be told');
    return told;
}

registerSafe('sign-out', async () => ({ told: await signOut(), ...state() }));

/**
 * Asks the person on the page to sign in again, for a step that needs a recent
 * sign-in (#571): a promise of whether they did. Requests that come at the
 * same time wait for the same answer.
 */
function confirm() {
    if (confirming) return confirming.asked;
    if (!getWindow()) return Promise.resolve(false);
    let end;
    const asked = new Promise((resolve) => { end = resolve; });
    // The page answers; this is for a page that was closed or loaded again.
    const timer = setTimeout(() => end(false), CONFIRM_MS);
    confirming = { asked, end };
    asked.finally(() => { clearTimeout(timer); confirming = null; });
    send('confirm-person');
    return asked;
}

registerSafe('confirm-person-begin', async () => {
    const s = current();
    if (!s) return { ok: false, error: 'you are signed out' };
    if (waiting) waiting.abort(); // the person asked for the page once more
    const mine = new AbortController();
    waiting = mine;
    try {
        await s.again({ signal: mine.signal, open: (url) => shell.openExternal(url) });
        logInfo(`[sign-in] ${s.person.id} signed in again`);
        return { ok: true };
    } catch (e) {
        logInfo(`[sign-in] not confirmed: ${e.message}`);
        return { ok: false, error: e.message };
    } finally {
        if (waiting === mine) waiting = null;
    }
});

registerSafe('confirm-person-end', (_evt, yes) => { if (confirming) confirming.end(yes === true); return { success: true }; });

module.exports = { current, confirm };
