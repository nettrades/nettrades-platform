// =============================================================================
// FILE: launcher/test-e2e/web-services.js
// PURPOSE:
//   The services of the server (#778, services-admin.js) in a real window of
//   the console: what needs somebody stands first, a service is stopped and
//   started, the Coordinator itself is restarted and is away meanwhile, and the
//   server refuses. The server's visits come when the test says so.
//
//   Run: npm run test:web-services   (needs a display). test/screens.test.js
//   runs it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

const server = require('./services-stand-in')(EVIL);
let away = false; // the Coordinator, while it starts again

function answer({ method, pathname, body, json }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    if (!pathname.startsWith('/admin/api/coordinator/service-desk')) return false;
    return away ? json({ detail: 'Asking the Coordinator failed' }, 502) : json(...server.answer(method, body));
}

app.whenReady().then(async () => {
    const site = await webApp({ '/admin': ['admin.html', { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=services`);
    const box = "document.querySelector('.services-admin')";
    const labelled = (text) => `[...${box}.querySelectorAll('button')].find((b) => (b.getAttribute('aria-label') || b.textContent) === ${JSON.stringify(text)})`;
    const press = (what) => p.js(`${what}.click(); 0;`);
    const says = (text) => `${box}?.textContent.includes(${JSON.stringify(text)})`;
    const rowOf = (service) => `${box}.querySelector('[data-service=${JSON.stringify(service)}]')`;
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js('new Promise((r) => setTimeout(r, 900))');
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };
    const last = () => JSON.stringify(server.asked.at(-1));

    await p.until('the services', `${says('Speech to text')} && ${says('another <img')}`);
    checks.whatFailsIsFirst = await p.js(`${box}.querySelector('li').textContent.includes('🔴 Does not answer') && !${box}.querySelector('li').textContent.includes('3 days') && ${rowOf('grafana')}.textContent.includes('🟢 Running for 3 days') && ${says('failed and started again: 4×')}`);
    checks.sayWhatTheyAre = await p.js(`${rowOf('langgraph-server')}.textContent.includes('answers questions and runs the agents')`);
    checks.oneCantBeStopped = await p.js(`!!${labelled('Restart: AI Router')} && !${labelled('Stop: AI Router')}`);
    checks.whatEndedHasNoButton = await p.js(`${rowOf('infra-migrate')}.querySelectorAll('button').length === 0 && ${rowOf('infra-migrate')}.textContent.includes('⚪ Finished')`);
    await picture('services.png');

    // Stopping asks first.
    await press(labelled('Stop: Charts'));
    checks.stoppingAsksFirst = await p.js(`${says('Stop Charts?')} && document.activeElement === ${labelled('Leave it')}`) && server.asked.length === 0;
    await press(labelled('Leave it'));
    checks.leftAsItIs = await p.js(`!${says('Stop Charts?')}`) && server.asked.length === 0;
    await press(labelled('Stop: Charts'));
    await press(labelled('Stop it'));
    await p.until('that it waits', `${says('Charts stops. Asked for by Ada <img')} && ${says('The server comes for it within a minute.')}`);
    checks.asksForThatService = last() === JSON.stringify(['POST', { what: 'stop', service: 'grafana' }]);
    checks.oneOrderAtATime = await p.js(`${box}.querySelectorAll('li button').length === 0`);
    await picture('services-waiting.png');
    server.come();
    await p.until('that it is stopped', `${says('Charts was stopped.')} && ${rowOf('grafana')}.textContent.includes('🟡 Stopped for less than a minute')`);

    // Starting stops nothing, so it asks nothing.
    await press(labelled('Start: Charts'));
    await p.until('that it waits', says('Charts starts. Asked for by'));
    await press(labelled('Take it back'));
    await p.until('that it is taken back', says('Taken back.'));
    checks.takesItBack = server.asked.at(-1)[0] === 'DELETE';
    await press(labelled('Start: Charts'));
    await p.until('that it waits', says('Charts starts. Asked for by'));
    server.come('backup');
    await p.until('why not', `${says('Charts: A backup is being made.')} && !!${box}.querySelector('.connections-status.failed')`);

    // The Coordinator is away while it starts again.
    await press(labelled('Restart: AI Router'));
    checks.saysThatThePageIsAway = await p.js(says('This page and the chat are away for a moment.'));
    await press(labelled('Restart it'));
    await p.until('that it waits', says('AI Router starts again. Asked for by'));
    away = true;
    await p.until('that it is away', says("The Coordinator doesn't answer at the moment"));
    server.come();
    away = false;
    await p.until('that it is back', `${says('AI Router was started again.')} && !${says("doesn't answer at the moment")}`);
    checks.isText = await p.js("document.title !== 'owned' && !document.querySelector('.services-admin img')");

    // Who may only look has no buttons, and hears when the server is silent.
    server.now.may_change = false;
    server.now.silent = true;
    const q = await visit(`${site.base}/admin?tab=services`);
    await q.until('the services', says('Charts'));
    checks.onlyLooking = await q.js(`${box}.querySelectorAll('button').length === 0`);
    checks.saysThatTheServerIsSilent = await q.js(says('systemctl status nettrades-service-console.timer'));

    checks.pagesFollowThePolicy = p.violations.length + q.violations.length === 0;
    finish(checks, { violations: [...p.violations, ...q.violations] });
});
