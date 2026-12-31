// =============================================================================
// FILE: launcher/test-e2e/organisation-updates.js
// PURPOSE:
//   Settings, Updates on a computer whose organisation decides about updates
//   (#321), on the real page with a stub window.api (update-stub-preload.js):
//   it says who decided, and on which day a version comes that is out already.
//   Run: npm run test:organisation-updates
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
process.env.NT_ORGANISATION = 'yes';
const { app, open, finish } = require('./screen');

app.whenReady().then(async () => {
    const { js, until, violations } = await open('update-stub-preload.js');
    const screen = "document.querySelector('.tab-content.active')";
    // Shows the screen anew with this state, and gives its text.
    const shows = async (state, words) => {
        await js(`window.api.testRule(${JSON.stringify(state)}); switchTab('home'); switchTab('updates'); 0;`);
        await until(words, `${screen}.textContent.includes(${JSON.stringify(words)})`);
        return js(`${screen}.textContent`);
    };
    const day = await js("new Date('2027-01-08T10:00:00Z').toLocaleDateString([], { dateStyle: 'medium' })");
    const later = await shows({ status: 'later', version: '1.5.0', until: Date.parse('2027-01-08T10:00:00Z'), organisation: { by_themselves: true, wait_days: 7 } }, 'Version 1.5.0 is out.');
    const stopped = await shows({ status: 'stopped', organisation: { by_themselves: false, wait_days: 0 } }, 'no updates for now');
    const major = await shows({ status: 'waiting', version: '2.0.0', next: '2.0.0', organisation: { by_themselves: true, wait_days: 0, major: 1 } }, 'Version 2.0.0 is there.');
    const asks = await js(`[...${screen}.querySelectorAll('button')].some((b) => b.textContent.startsWith('Get version'))`);
    const alone = await shows({ status: 'uptodate', organisation: null }, 'Only an administrator can turn them off.');

    finish({
        saysWhoDecidedAndHowLong: later.includes('Set by your organisation: they come by themselves, 7 days after a version is out.'),
        saysTheDay: later.includes(`It comes on ${day}.`),
        saysThatNoneCome: stopped.includes('Set by your organisation: no updates for now.') && !stopped.includes('It comes on'),
        aMajorVersionFollowsTheCoordinator: major.includes("It comes after your organisation's Coordinator has it.") && !asks,
        nothingOfAnOrganisationOnItsOwn: !alone.includes('Set by your organisation'),
        noCspViolation: violations.length === 0,
    }, { later, stopped, major, alone });
});
