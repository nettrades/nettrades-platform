// =============================================================================
// FILE: launcher/view-level.js
// PURPOSE:
//   The Launcher's two views (#300, part of #296):
//     simple    the default. Only what a person needs on their own computer:
//               AI Chat, Models, Connect apps, Settings and About. Opens on
//               AI Chat.
//     advanced  every screen the Launcher has (Coordinator, HUB, network,
//               operations and tools). Opens on the Dashboard.
//   Simple hides navigation only: nothing is turned off, and a link to an
//   Advanced screen still opens it. Within a screen, an element with the
//   class "advanced-only" is hidden in Simple (index.html's CSS, on the
//   body class "view-simple").
//
//   The level is stored by main.js in <userData>/config.json as viewLevel.
//   Anything that is not one of the two levels reads as simple, and is
//   refused when set.
//
//   index.html loads this as a plain script (ViewLevel), before page.js;
//   main.js and the tests load it through module.exports.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

(function (root) {
    'use strict';

    const LEVELS = Object.freeze(['simple', 'advanced']);
    const SIMPLE_TABS = Object.freeze(['chat', 'models', 'connect', 'settings', 'about']);

    const validLevel = (v) => typeof v === 'string' && LEVELS.includes(v);
    const normaliseLevel = (v) => (validLevel(v) ? v : 'simple');

    function isVisible(level, tab) {
        return normaliseLevel(level) === 'advanced' || SIMPLE_TABS.includes(tab);
    }

    function startTab(level) {
        return normaliseLevel(level) === 'advanced' ? 'dashboard' : 'chat';
    }

    const api = { LEVELS, SIMPLE_TABS, validLevel, normaliseLevel, isVisible, startTab };
    root.ViewLevel = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
