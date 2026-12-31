// =============================================================================
// FILE: launcher/updater.js
// PURPOSE:
//   Decide whether the Launcher can update itself (issue #99).
//
//   electron-updater reads its feed from app-update.yml, which
//   electron-builder writes from `build.publish` in package.json (GitHub
//   Releases of nettrades/nettrades-platform). It only works for some ways of
//   installing the Launcher:
//
//     Windows NSIS installer   yes
//     Windows portable .exe    no  (nothing to update in place)
//     macOS .dmg (+ .zip feed) yes, but only when the app is Developer-ID
//                              signed; an unsigned build reports an error
//     Linux AppImage           yes (needs $APPIMAGE, set by the AppImage runtime)
//     Linux .deb               no  (the package manager owns /opt; a newer
//                              .deb or apt updates it)
//     dev run (`electron .`)   no
//
//   Linux (#193): an AppImage update installs only after its release
//   metadata's Ed25519 signature and the downloaded file's hash are checked
//   (update-signature.js). Until then autoInstallOnAppQuit stays off.
//
//   Installing (ADR-041, standalone NODE). A downloaded update installs
//   silently at the next quit or restart; the Launcher never asks with a
//   dialog, and restarts by itself only in hours that the person chose for
//   it, while nobody uses the computer (restartDue). Once an update has waited
//   NOTICE_AFTER_MS (24 h) without installing, the page shows a
//   non-blocking "Restart to finish the update" notice (noticeDue); only
//   the person's "Restart now" installs it before the next quit. ADR-041
//   asks for the notice for security releases; release metadata does not
//   mark them yet, so every pending update gets it after 24 h.
//
//   A new major version (#602) isn't even downloaded until the person says so,
//   once (askFirst). Everything else comes without a question.
//
//   A computer that belongs to an organisation follows its rule (#321):
//   whether updates come by themselves, and how many days a version is out
//   before it is taken. The NODE has it from the Coordinator. While the NODE
//   doesn't answer, the rule it gave last counts (organisationRule, held).
//
//   Turning automatic updates off is for administrators only (ADR-041):
//   NETTRADES_DISABLE_AUTO_UPDATE=1, or a managed policy the person can't
//   change (managedPolicy): on Linux /etc/nettrades/launcher-policy.json,
//   on macOS /Library/Application Support/NETTRADES/launcher-policy.json,
//   each owned by root and writable by root only, holding
//   {"autoUpdate": false}; on Windows the registry value
//   HKLM\SOFTWARE\Policies\NETTRADES\Launcher AutoUpdate = 0 (DWORD).
//   Settings shows whether updates are on and why not.
//
//   The bundled Node daemon and llama-server (resources/node) are part of the
//   app, so a Launcher update also updates them. An installed Node service is
//   a separate copy; node-daemon.js `serviceUpdateAvailable` offers to update
//   it after a Launcher update.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// =============================================================================
'use strict';

const fs = require('fs');
const path = require('path');

const CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000;
const FIRST_CHECK_DELAY_MS = 5000;
const NOTICE_AFTER_MS = 24 * 60 * 60 * 1000;
const NOTICE_CHECK_INTERVAL_MS = 10 * 60 * 1000;
const IDLE_SECONDS = 15 * 60;
const RELEASES_API = 'https://api.github.com/repos/nettrades/nettrades-platform/releases?per_page=100';

/**
 * True when the "Restart to finish the update" notice should show: an
 * update was downloaded at least NOTICE_AFTER_MS ago and is still waiting.
 * Unknown values mean no.
 */
function noticeDue({ downloadedAt, now } = {}) {
    if (typeof downloadedAt !== 'number' || !Number.isFinite(downloadedAt)) return false;
    if (typeof now !== 'number' || !Number.isFinite(now)) return false;
    return now - downloadedAt >= NOTICE_AFTER_MS;
}

const majorOf = (version) => { const m = /^v?(\d+)\./.exec(String(version)); return m ? Number(m[1]) : null; };

/**
 * True when a person says first whether this version may come (#602). Patches
 * and minor versions come by themselves; a new major version may change how
 * something works. approved is the major version that they agreed to.
 */
function askFirst({ current, version, approved, rule = null } = {}) {
    const [now, next] = [majorOf(current), majorOf(version)];
    if (now === null || next === null) return true;
    // In an organisation the computers follow their Coordinator (ADR-041), so
    // an administrator approves it there, and nobody here is asked.
    if (rule && rule.major) return next > now && next > rule.major;
    return next > now && next !== approved;
}

const MOST_WAIT_DAYS = 30; // settings.py on the Coordinator

/**
 * The organisation's rule for updates: { by_themselves, wait_days, major }, or
 * null when there is none. answer is what the NODE says about its policy, last
 * the rule that it gave before. major is the Coordinator's major version, 0 when
 * it isn't known.
 */
function organisationRule(answer, last = null) {
    if (!answer || answer.success !== true || !answer.data) return last;
    const { enrolled, organisation } = answer.data;
    const rule = enrolled === true && organisation ? organisation.updates : null;
    if (!rule) return null;
    const days = Number.isInteger(rule.wait_days) ? Math.min(Math.max(rule.wait_days, 0), MOST_WAIT_DAYS) : 0;
    return { by_themselves: rule.by_themselves === true, wait_days: days, major: Number.isInteger(rule.major) && rule.major > 0 ? rule.major : 0 };
}

/**
 * Until when a version waits under this rule, as a time in ms; null when it
 * may come now. A release without a date doesn't wait: electron-builder gives
 * every one a date, and never updating would be worse.
 */
function heldUntil({ rule, releaseDate, now }) {
    if (!rule || !rule.wait_days) return null;
    const until = Date.parse(releaseDate) + rule.wait_days * 24 * 60 * 60 * 1000;
    return until > now ? until : null;
}

function versionParts(tag) {
    const match = /^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/.exec(String(tag || ''));
    return match ? match.slice(1).map(Number) : null;
}

function compareVersions(left, right) {
    for (let i = 0; i < left.length; i += 1) {
        if (left[i] !== right[i]) return left[i] - right[i];
    }
    return 0;
}

/** Newest published release newer than current, on the same major version. */
function newestOf(releases, current) {
    const installed = versionParts(`v${current}`);
    if (!installed || !Array.isArray(releases)) return null;
    let newest = null;
    for (const release of releases) {
        if (!release || release.draft || release.prerelease) continue;
        const parts = versionParts(release.tag_name);
        if (!parts || parts[0] !== installed[0]) continue;
        if (compareVersions(parts, installed) <= 0) continue;
        if (!newest || compareVersions(parts, newest.parts) > 0) {
            newest = { parts, version: parts.join('.') };
        }
    }
    return newest ? newest.version : null;
}

async function releaseList(fetchReleases) {
    const response = await fetchReleases(RELEASES_API, {
        headers: { Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' },
        signal: AbortSignal.timeout(10_000),
    });
    if (!response || !response.ok) throw new Error(`GitHub releases returned HTTP ${response ? response.status : 'no response'}`);
    const releases = await response.json();
    if (!Array.isArray(releases)) throw new Error('GitHub releases returned an invalid list');
    return releases;
}

const POLICY_FILES = {
    linux: '/etc/nettrades/launcher-policy.json',
    darwin: '/Library/Application Support/NETTRADES/launcher-policy.json',
};
const POLICY_REG_KEY = 'HKLM\\SOFTWARE\\Policies\\NETTRADES\\Launcher';

// Owned by root and writable by root only: the person (unless they are an
// administrator) can't have written it.
function adminOnly(st) {
    return !!st && st.uid === 0 && (st.mode & 0o022) === 0;
}

/**
 * The administrator's managed policy for automatic updates:
 * { autoUpdate: false, source } when it turns them off, else
 * { autoUpdate: true }. A policy file that isn't a regular file owned by
 * root and writable by root only (it and its folder), or that can't be
 * read as JSON, is ignored, so a user can't turn updates off by writing
 * one. Errors never turn updates off.
 */
function managedPolicy({ platform = process.platform,
    statSync = (p) => fs.statSync(p), readFile = (p) => fs.readFileSync(p, 'utf8'),
    regQuery = defaultRegQuery } = {}) {
    const on = { autoUpdate: true };
    try {
        if (platform === 'win32') {
            const out = regQuery(POLICY_REG_KEY, 'AutoUpdate');
            const m = /AutoUpdate\s+REG_DWORD\s+0x([0-9a-f]+)/i.exec(out || '');
            if (m && parseInt(m[1], 16) === 0) {
                return { autoUpdate: false, source: `the ${POLICY_REG_KEY} policy` };
            }
            return on;
        }
        const file = POLICY_FILES[platform];
        if (!file) return on;
        const st = statSync(file);
        if (!st.isFile() || !adminOnly(st) || !adminOnly(statSync(path.dirname(file)))) return on;
        const v = JSON.parse(readFile(file));
        if (v && v.autoUpdate === false) return { autoUpdate: false, source: file };
    } catch (_) { /* no policy, or unreadable: updates stay on */ }
    return on;
}

function defaultRegQuery(key, name) {
    // reg.exe answers non-zero when the key or value is missing.
    const { execFileSync } = require('child_process');
    return execFileSync('reg', ['query', key, '/v', name], { encoding: 'utf8', timeout: 5000, windowsHide: true });
}

/**
 * The Linux package type electron-builder records in <resources>/package-type
 * ("deb", "rpm", "pacman"), or null when there is none (AppImage, other OSes).
 */
function packageType(resourcesPath, { readFile = (p) => fs.readFileSync(p, 'utf8') } = {}) {
    if (!resourcesPath) return null;
    try {
        const t = readFile(path.join(resourcesPath, 'package-type')).trim();
        return /^[a-z]{1,16}$/.test(t) ? t : null;
    } catch (_) {
        return null;
    }
}

// The hours in which a waiting update may restart the Launcher, when the
// person asked for that. Off at first (ADR-041: no restart unasked).
const hourOf = (v) => Number.isInteger(v) && v >= 0 && v <= 23;
const validPlan = (p) => !!p && typeof p.restart === 'boolean' && hourOf(p.from) && hourOf(p.to) && p.from !== p.to;
const planOf = (p) => (validPlan(p) ? { restart: p.restart, from: p.from, to: p.to } : { restart: false, from: 2, to: 5 });

/**
 * True when a waiting update may restart the Launcher now: the person asked
 * for it, it is one of their hours, and nobody has used the computer for a
 * while. The hours may go past midnight. now is a Date in local time.
 */
function restartDue({ plan, downloadedAt, now, idleSeconds }) {
    if (!plan.restart || downloadedAt === null || idleSeconds < IDLE_SECONDS) return false;
    const hour = now.getHours();
    return plan.from < plan.to ? hour >= plan.from && hour < plan.to : hour >= plan.from || hour < plan.to;
}

/**
 * Returns { enabled: true } or { enabled: false, reason } for this install.
 * Pure apart from reading <resources>/package-type, so it is unit-tested.
 */
function updateSupport({ isPackaged, platform = process.platform, env = process.env,
    resourcesPath = process.resourcesPath, readFile,
    signingKey = require('./update-signing-key').UPDATE_SIGNING_PUBLIC_KEY,
    policy = { autoUpdate: true }, hasFeed = true } = {}) {
    const off = (reason) => ({ enabled: false, reason });
    if (!isPackaged) return off('development run (the app is not packaged)');
    if (env.NETTRADES_DISABLE_AUTO_UPDATE === '1') return off('turned off by your administrator (NETTRADES_DISABLE_AUTO_UPDATE=1)');
    if (policy && policy.autoUpdate === false) return off(`turned off by your administrator (${policy.source || 'managed policy'})`);
    if (platform === 'win32' && env.PORTABLE_EXECUTABLE_DIR) {
        return off('portable build: download the new version from the releases page');
    }
    if (platform === 'linux') {
        const t = packageType(resourcesPath, { readFile });
        if (t) return off(`installed from a .${t} package: update it with the package manager or a newer .${t}`);
        if (!env.APPIMAGE) return off('not running from an AppImage');
        // Linux updates install only after their metadata signature is
        // checked (update-signature.js, #193); without a key nothing can be.
        if (!signingKey) return off('no update signing key is built into this Launcher');
    }
    if (!hasFeed) return off('this copy was not made by an installer, so it does not know where its updates are');
    return { enabled: true };
}

/** Why looking for an update failed, for a person. The log has the whole error. */
function plainError(message) {
    const text = String(message || '').trim();
    if (/net::ERR_|ENOTFOUND|EAI_AGAIN|ECONN|ETIMEDOUT|ENETUNREACH/.test(text)) return 'the internet, or the page with the updates, could not be reached';
    if (/\b404\b|No published versions/.test(text)) return 'no new version has been published there yet';
    const line = text.split('\n')[0].trim();
    return line.length > 160 ? `${line.slice(0, 159)}…` : line || 'unknown error';
}

module.exports = {
    IDLE_SECONDS,
    askFirst, organisationRule, heldUntil, majorOf, newestOf, releaseList, RELEASES_API, updateSupport, plainError, packageType, noticeDue, restartDue, planOf, validPlan, managedPolicy, POLICY_FILES, POLICY_REG_KEY,
    CHECK_INTERVAL_MS, FIRST_CHECK_DELAY_MS, NOTICE_AFTER_MS, NOTICE_CHECK_INTERVAL_MS,
};
