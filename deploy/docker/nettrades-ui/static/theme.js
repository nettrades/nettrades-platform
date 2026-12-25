// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/theme.js
// PURPOSE:
//   Light or dark, for the chat and the admin console. It runs in <head>,
//   before the page is drawn, so a page never shows the other theme first.
//   The button with the id "theme-toggle" changes it, and the browser
//   remembers the choice; until there is one, the system's setting is used.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function () {
    'use strict';
    const KEY = 'nettrades-theme';
    const page = document.documentElement;

    // A browser that is set to store nothing refuses localStorage.
    function chosen() {
        try { return localStorage.getItem(KEY); } catch (_) { return null; }
    }

    function show(theme) {
        page.dataset.theme = theme;
        const button = document.getElementById('theme-toggle');
        if (button) button.textContent = theme === 'dark' ? '🌙' : '☀️';
    }

    const system = window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
    show(['light', 'dark'].includes(chosen()) ? chosen() : system);

    document.addEventListener('DOMContentLoaded', () => {
        show(page.dataset.theme);
        document.getElementById('theme-toggle').addEventListener('click', () => {
            show(page.dataset.theme === 'dark' ? 'light' : 'dark');
            try { localStorage.setItem(KEY, page.dataset.theme); } catch (_) { /* until the page is closed, then */ }
        });
    });
})();
