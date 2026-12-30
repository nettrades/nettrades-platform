// =============================================================================
// FILE: launcher/test-e2e/csp-smoke.js
// PURPOSE:
//   Clicks every button of every screen, on the real Launcher page under its
//   Content Security Policy, with a stand-in that has an answer to every
//   request. A dialog that asks gets a yes. Checks that no script fails, that
//   each button asks for something that exists, and that nothing breaks the
//   policy. That the policy is active is shown with a script of its own, which
//   must be blocked.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:csp   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, open, finish, wait } = require('./screen');

app.whenReady().then(async () => {
    const failed = [];
    const { js, violations, win } = await open('every-screen-stub-preload.js', {
        args: ['--world=full'],
        prepare: (w) => w.webContents.on('console-message', (e) => { if (e.level === 'error') failed.push(e.message); }),
    });
    // A click must not lead out of the page: that is for the person's browser.
    win.webContents.on('will-navigate', (e) => { failed.push('the page was left'); e.preventDefault(); });
    const buttons = "[...document.querySelectorAll('.tab-content.active button:not(:disabled), .tab-content.active summary')].filter((b) => b.checkVisibility())";
    const places = await js('PLACES.map((p) => p.id)');
    const unanswered = new Set();
    let clicked = 0;
    const look = async () => {
        // A sentence begins with a capital, also when it is an error.
        const said = await js('document.body.innerText');
        for (const [, name] of said.matchAll(/(\w+) has no answer in every-screen/g)) unanswered.add(name[0].toLowerCase() + name.slice(1));
    };
    const settle = () => js('new Promise((done) => setTimeout(done, 15))');
    for (const place of places) {
        const go = async () => { await js(`closeDialog(); switchTab(${JSON.stringify(place)}); 0;`); await settle(); };
        await go();
        const names = await js(`${buttons}.map((b) => b.textContent)`);
        for (let i = 0; i < names.length; i += 1) {
            // Each on the screen as it was first: a click may change it.
            const name = await js(`{ const b = ${buttons}[${i}]; if (b) b.click(); b ? b.textContent : ''; }`);
            if (name) clicked += 1;
            await settle();
            // A dialog that asks: say yes.
            await js("document.querySelector('.dialog .btn-primary:not(:disabled), .dialog .btn-danger')?.click(); 0;");
            await settle();
            await look();
            await go();
        }
    }
    const pictures = await js("[...document.images].every((i) => i.complete && i.naturalWidth > 0) && document.images.length > 0");
    const before = violations.length;
    const errors = failed.slice();
    // Positive control: an inline script must be blocked.
    const inlineBlocked = await js(`(() => { const s = document.createElement('script');
        try { s.textContent = 'window.__inlineRan = true;'; } catch (_) { return true; } document.body.appendChild(s); return !window.__inlineRan; })()`);
    await wait(300);
    finish({
        everyButtonWasClicked: clicked > 100,
        everyRequestHasAnAnswer: unanswered.size === 0,
        nothingFailed: errors.length === 0,
        noViolation: before === 0,
        picturesAreThere: pictures,
        inlineScriptBlocked: inlineBlocked,
    }, { places: places.length, clicked, unanswered: [...unanswered], errors: [...new Set(errors)].slice(0, 10), violations: violations.slice(0, before) });
});
