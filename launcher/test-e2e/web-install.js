// =============================================================================
// FILE: launcher/test-e2e/web-install.js
// PURPOSE:
//   Whether a browser would install the web pages like an app (#290): its own
//   check of the manifest, the icons and the page's policy finds nothing
//   wrong. It asks Chromium through its tools for developers.
//
//   Run: npm run test:web-install   (needs a display). test/screens.test.js
//   runs it with the others.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, visit, finish } = require('./screen');
const { webApp } = require('./web-app');

app.whenReady().then(async () => {
    const site = await webApp({ '/chat': ['index.html', { user_name: 'ada' }] },
        ({ pathname, json }) => (pathname.startsWith('/ui/') ? json({ status: 'ok', data: [], notifications: [], unread: 0, again_in: 60 }) : false));
    const p = await visit(`${site.base}/chat`);
    const tools = p.win.webContents.debugger;
    tools.attach();
    const { url, errors, data } = await tools.sendCommand('Page.getAppManifest');
    const { installabilityErrors } = await tools.sendCommand('Page.getInstallabilityErrors');
    const manifest = JSON.parse(data || '{}');
    const checks = {
        found: url === `${site.base}/static/manifest.json`,
        noErrorInIt: errors.length === 0,
        // The window of a test is of no profile that installs anything, which
        // Chromium may say. Everything about the page itself is wrong here.
        nothingWrong: installabilityErrors.filter((e) => e.errorId !== 'in-incognito').length === 0,
        opensTheChat: manifest.start_url === '/chat',
        noCspViolation: p.violations.length === 0,
        nothingInTheBackground: await p.js('navigator.serviceWorker.getRegistrations().then((r) => r.length === 0)'),
    };
    finish(checks, { errors, installabilityErrors, violations: p.violations });
});
