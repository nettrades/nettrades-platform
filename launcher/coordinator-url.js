// =============================================================================
// FILE: launcher/coordinator-url.js
// PURPOSE:
//   Build the URL of a Coordinator service from the server address saved in
//   Settings (config.json "proxyUrl"), a service port and a path.
//
//   The saved address may carry a port (the default is http://localhost:8090),
//   a path or no scheme. The old code appended ":8000" to it as a string, so
//   after Settings was saved every Coordinator call went to
//   "http://localhost:8090:8000/..." and failed (Launcher retest A2). This
//   keeps the scheme and host, replaces the port, and sets the path.
//
//   Path pieces that come from the page (an agent, task or notification id,
//   a service name) are wrapped in seg() and percent-encoded, so "../x" or
//   "?a" cannot reach a different route. Plain strings are literal path text
//   written in main.js. Anything else is refused, so a call site that forgets
//   seg() fails loudly instead of putting a raw value into the path.
//
//   Only the scheme and host of the saved address are used: a path prefix in
//   it (for example a reverse proxy at https://host/coordinator) is not kept.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// =============================================================================
'use strict';

const BAD_ADDRESS = 'The Coordinator address in Settings is not a valid http(s) address';

const SEG = Symbol('coordinator-url segment');

/** Mark a value from the page as one path segment, to be percent-encoded. */
function seg(value) {
    return { [SEG]: true, value };
}

/**
 * coordinatorUrl(serverUrl, port, '/fixed/', seg(valueFromPage), '/fixed', ...)
 * String pieces are literal path text from main.js; seg() pieces are values
 * from the page and are encoded. Throws an Error with a clear message when
 * the address, port or a piece is unusable.
 */
function coordinatorUrl(serverUrl, port, path, ...rest) {
    let s = String(serverUrl ?? '').trim();
    if (!s) throw new Error(BAD_ADDRESS);
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) s = `http://${s}`;
    let u;
    try {
        u = new URL(s);
    } catch {
        throw new Error(BAD_ADDRESS);
    }
    if ((u.protocol !== 'http:' && u.protocol !== 'https:') || !u.hostname || u.username || u.password) {
        throw new Error(BAD_ADDRESS);
    }
    if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error(`invalid Coordinator port: ${port}`);
    if (typeof path !== 'string' || !path.startsWith('/')) throw new Error(`invalid Coordinator path: ${path}`);
    let p = path;
    for (const piece of rest) {
        if (typeof piece === 'string') p += piece;
        else if (piece && piece[SEG] === true) p += encodeURIComponent(String(piece.value ?? ''));
        else throw new Error('invalid Coordinator path piece: wrap values from the page in seg()');
    }
    // u.hostname keeps IPv6 brackets; u.host would also keep the old port.
    return `${u.protocol}//${u.hostname}:${port}${p}`;
}

module.exports = { coordinatorUrl, seg, BAD_ADDRESS };
