// =============================================================================
// FILE: launcher/test-e2e/web-hours.js
// PURPOSE:
//   The organisation's working hours (#174) in a real window: an administrator
//   sets them in the console (hours-admin.js), and an auditor reads them.
//
//   Run: npm run test:web-hours   (needs a display). test/screens.test.js runs
//   it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { app, visit, finish } = require('./screen');
const { webApp, EVIL } = require('./web-app');

// A stand-in for src/core/routes/working_hours.py.
let hours = null;
let mayChange = true;
const asked = [];
const shown = () => ({ hours, working_now: hours && true, until: hours && '2027-01-04T18:00:00+00:00', may_change: mayChange, changed_by: 'prn_1', changed_by_name: 'Ada', changed_at: '2026-12-31T10:00:00Z' });

function answer({ method, url, pathname, body, json }) {
    if (pathname.startsWith('/ui/notifications')) return json({ notifications: [], unread: 0, again_in: 60 });
    const at = pathname.replace('/admin/api/coordinator', '');
    if (at === '/first-page') return json({ detail: 'not here' }, 503);
    if (at === '/settings') return json({ settings: [], may_change: mayChange });
    if (!at.startsWith('/working-hours')) return false;
    if (at === '/working-hours/holidays') return json({ countries: { GB: [{ code: 'ENG', name: 'England' }, { code: 'SCT', name: `Scotland ${EVIL}` }], FR: [] } });
    if (at.startsWith('/working-hours/holidays/')) {
        asked.push(url.replace('/admin/api/coordinator', ''));
        const names = [`New Year's Day ${EVIL}`, 'Good Friday', 'Easter Monday', 'Early May', 'Spring', 'Summer', 'Christmas Day'];
        return json({ days: names.map((name, i) => ({ name, day: `2027-0${i + 1}-01` })) });
    }
    if (method === 'PUT') {
        const sent = JSON.parse(body).hours;
        if (sent && sent.time_zone === 'Nowhere') return json({ detail: `time_zone is a name such as Europe/London ${EVIL}` }, 422);
        hours = sent;
    }
    return json(shown());
}

app.whenReady().then(async () => {
    const site = await webApp({ '/admin': ['admin.html', { user_name: 'ada', is_admin: 'yes', sees_people: 'yes' }] }, answer);
    const checks = {};
    const p = await visit(`${site.base}/admin?tab=settings`);
    const box = "document.querySelector('.hours-admin')";
    const says = (text) => `${box}?.textContent.includes(${JSON.stringify(text)})`;
    const labelled = (text) => `[...${box}.querySelectorAll('button')].find((b) => (b.getAttribute('aria-label') || b.textContent) === ${JSON.stringify(text)})`;
    const field = (label) => `${box}.querySelector('[aria-label=${JSON.stringify(label)}]')`;
    const press = (what) => p.js(`${what}.click(); 0;`);
    const type = (what, text, event = 'input') => p.js(`${what}.value = ${JSON.stringify(text)}; ${what}.dispatchEvent(new Event('${event}')); 0;`);
    const harmless = `document.title !== 'owned' && !${box}.querySelector('img')`;
    const picture = async (name) => {
        if (!process.env.SHOTS) return;
        await p.js(`${box}.scrollIntoView(); new Promise((r) => setTimeout(r, 900))`);
        await p.win.webContents.capturePage();
        fs.writeFileSync(path.join(process.env.SHOTS, name), (await p.win.webContents.capturePage()).toPNG());
    };

    await p.until('that there are none', says('No working hours are set'));
    checks.nothingIsSavedByLooking = hours === null;
    await press(labelled('Set working hours'));
    checks.beginsWithAnOffice = await p.js(`${field('Friday, from')}.value === '08:00' && !${field('Saturday, from')} && ${box}.querySelector('input[list]').value === Intl.DateTimeFormat().resolvedOptions().timeZone`);

    // A lunch break on Monday, a night shift on Saturday, Friday free.
    await type(`${box}.querySelector('input[list]')`, 'Nowhere');
    await type(field('Monday, until'), '12:30');
    await press(labelled('Monday: add hours'));
    await press(labelled('Friday: take 08:00 away'));
    await press(labelled('Saturday: add hours'));
    await type(field('Saturday, from'), '22:00');
    await type(field('Saturday, until'), '06:00');
    checks.aDayIsOneLine = await p.js(`${field('Tuesday, from')}.getBoundingClientRect().top === ${field('Tuesday, until')}.getBoundingClientRect().top`);
    checks.aNightShiftIsSaid = await p.js(says('until the next day'));
    // The browser asks for the times that are missing, before anything is sent.
    await press(`${box}.querySelector('[type=submit]')`);
    checks.nothingHalfIsSent = hours === null;
    await p.js(`{ const f = [...${box}.querySelectorAll('[aria-label="Monday, from"], [aria-label="Monday, until"]')].slice(2); ['13:30', '00:00'].forEach((t, i) => { f[i].value = t; f[i].dispatchEvent(new Event('input')); }); } 0;`);

    // Public holidays, by country and part.
    await type(field('Country of the public holidays'), 'GB', 'change');
    await p.until('those of the country', says('Next: New Year'));
    await type(field('Part of the country'), 'ENG', 'change');
    await p.until('how many more', says('and 2 more in the next twelve months'));
    checks.holidaysAreText = await p.js(harmless);
    checks.asksForTheCountry = asked.join() === '/working-hours/holidays/GB,/working-hours/holidays/GB?part=ENG';
    await press(labelled('Add a closure'));
    await type(field('What it is'), 'Winter break');
    await type(field('First day'), '2026-12-24');
    await picture('hours-form.png');

    await press(`${box}.querySelector('[type=submit]')`);
    await p.until('why not', says('Not saved: time_zone is a name such as Europe/London <img'));
    checks.whatWasTypedStays = await p.js(`${harmless} && ${field('What it is')}.value === 'Winter break'`);
    await type(`${box}.querySelector('input[list]')`, 'Europe/London');
    await press(`${box}.querySelector('[type=submit]')`);
    await p.until('that it is saved', says('Saved.'));
    const office = [['08:00', '18:00']];
    checks.isSent = JSON.stringify(hours) === JSON.stringify({
        time_zone: 'Europe/London', week: { mon: [['08:00', '12:30'], ['13:30', '24:00']], tue: office, wed: office, thu: office, sat: [['22:00', '06:00']] },
        closed: [{ first: '2026-12-24', last: '2026-12-24', name: 'Winter break' }], holidays: { country: 'GB', part: 'ENG' },
    });
    checks.saysWhatIsNow = await p.js(`${says('It is working time now. That changes on')} && ${says('(Europe/London)')}`);
    checks.showsWhatIsSaved = await p.js(`${field('Part of the country')}.value === 'ENG' && ${field('Saturday, until')}.value === '06:00'`);

    // On a phone nothing goes over the edge.
    p.win.setContentSize(390, 844);
    await p.until('the narrow page', 'innerWidth < 500');
    checks.fitsOnAPhone = await p.js(`${box}.scrollWidth <= ${box}.clientWidth + 1`);
    await picture('hours-phone.png');
    p.win.setContentSize(1280, 900);

    // An auditor reads the same in words.
    mayChange = false;
    await p.js(`${box}.refresh(); 0;`);
    await p.until('it in words', says('Monday: 08:00–12:30, 13:30–24:00'));
    checks.anAuditorOnlyReads = await p.js(`!${box}.querySelector('input, select, button') && ${says('Friday: free')} && ${says('United Kingdom, England')} && ${says('Closed: Winter break')}`);
    await picture('hours-words.png');

    mayChange = true;
    await p.js(`${box}.refresh(); 0;`);
    await p.until('the form', `${box}.querySelector('form')`);
    await press(labelled('Take the working hours away'));
    await p.until('that they are gone', says('The working hours are gone.'));
    checks.canBeTakenAway = hours === null && await p.js(says('No working hours are set'));

    checks.pagesFollowThePolicy = p.violations.length === 0;
    finish(checks, { violations: p.violations });
});
