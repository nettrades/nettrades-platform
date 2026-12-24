// =============================================================================
// FILE: launcher/test-e2e/csp-smoke.js
// PURPOSE:
//   Loads the real Launcher page (index.html) in Electron, under its Content
//   Security Policy, with a stub window.api, and checks that:
//     - the policy is active: an injected inline script is blocked;
//     - every page action named in page-actions.js is a function on the page;
//     - every tab opens, and the page's buttons can be clicked (except
//       window controls and actions that change the system), with no
//       Content Security Policy violation other than the injected script.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:csp   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const path = require('node:path');
const { app, open, finish, wait, ROOT } = require('./screen');
const { PAGE_ACTIONS } = require(path.join(ROOT, 'page-actions.js'));

// Actions not clicked: window controls, links, and anything that changes the
// system (install, restore, revoke, rotate, stop/restart all, ...).
const SKIP = /^(api\.|stopAll|restartAll|regenerate|revoke|rotate|restore|createEmergency|runQuickSetup|install|confirmInstall)/;

app.whenReady().then(async () => {
    const { js, until, violations } = await open('csp-stub-preload.js');
    const missing = await js(`${JSON.stringify([...PAGE_ACTIONS])}.filter((n) => typeof window[n] !== 'function')`);
    const tabs = await js(`[...new Set([...document.querySelectorAll('[data-tab]')].map((e) => e.getAttribute('data-tab')))]`);
    for (const tab of tabs) {
        await js(`try { switchTab(${JSON.stringify(tab)}); } catch (e) { console.error(e.message); } 0;`);
        await until(`the ${tab} tab`, `document.getElementById(${JSON.stringify(`tab-${tab}`)})?.classList.contains('active')`);
        await wait(250); // what the tab loads and draws after it opens
    }
    const clicked = await js(`(() => { let n = 0; for (const b of document.querySelectorAll('[data-action]')) {
        if (!${SKIP}.test(b.getAttribute('data-action'))) { b.click(); n++; } } return n; })()`);
    await wait(1000);
    const before = violations.length;
    // Positive control: an inline script must be blocked.
    const inlineBlocked = await js(`(() => { const s = document.createElement('script');
        s.textContent = 'window.__inlineRan = true;'; document.body.appendChild(s); return !window.__inlineRan; })()`);
    await wait(300);
    finish({
        everyActionExists: missing.length === 0,
        everyTabOpens: tabs.length > 10,
        buttonsClicked: clicked > 10,
        noViolation: before === 0,
        inlineScriptBlocked: inlineBlocked,
    }, { tabs: tabs.length, clicked, missing, violations: violations.slice(0, before), controlReported: violations.length > before });
});
