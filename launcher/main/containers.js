// =============================================================================
// FILE: launcher/main/containers.js
// PURPOSE:
//   The services of the Coordinator on this computer, which are containers of
//   Docker Compose. scripts/compose.sh of the installation knows its files.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { registerSafe } = require('./context');
const { inside } = require('./deploy');

const compose = (...words) => inside(['bash', 'scripts/compose.sh', ...words]);

/** What Docker prints about containers: a list, or one line for each. */
const parse = (text) => (text.trim().startsWith('[') ? JSON.parse(text)
    : text.split('\n').filter((line) => line.trim().startsWith('{')).map((line) => JSON.parse(line)));

const why = (r) => (/compose\.sh: No such file/.test(r.err) ? 'This Coordinator is an older version. Update it first, in the Library.'
    : r.err.trim().split('\n').at(-1) || 'Docker did not answer.');
const answer = (r) => (r.code === 0 ? { success: true } : { success: false, error: why(r) });

registerSafe('list-containers', async () => {
    const r = await compose('ps', '--all', '--format', 'json');
    if (r.code !== 0) return { success: false, error: why(r) };
    try {
        return { success: true, containers: parse(r.out).map((c) => ({
            name: c.Name, service: c.Service, image: c.Image, state: c.State, health: c.Health || '', status: c.Status, code: c.ExitCode,
        })) };
    } catch (e) {
        return { success: false, error: `Docker's answer could not be read: ${e.message}` };
    }
});

// The name of a service (docker-compose.yaml), and never an option.
const validService = (name) => typeof name === 'string' && /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}$/.test(name);
const BAD_SERVICE = { success: false, error: 'invalid name of a service' };

for (const action of ['start', 'stop', 'restart']) {
    registerSafe(`${action}-container`, async (_, service) => (validService(service) ? answer(await compose(action, service)) : BAD_SERVICE));
}
registerSafe('start-all-containers', async () => answer(await compose('up', '--detach')));
registerSafe('stop-all-containers', async () => answer(await compose('stop')));

registerSafe('container-logs', async (_, service, lines) => {
    if (!validService(service)) return BAD_SERVICE;
    const last = Number.isInteger(lines) && lines > 0 && lines <= 5000 ? lines : 200;
    const r = await compose('logs', '--no-color', '--no-log-prefix', '--tail', String(last), service);
    return r.code === 0 ? { success: true, logs: r.out + r.err } : { success: false, error: why(r) };
});
