// =============================================================================
// FILE: launcher/view-level.js
// PURPOSE:
//   The Launcher's two views (#300, part of #296):
//     simple    the default. What a person needs on their own computer, and
//               the library to install more. Opens on the chat.
//     advanced  every screen: also a Coordinator's computers and the
//               organisation. Opens on Home.
//   Simple hides entries of the menu only: nothing is turned off, and a link
//   to another screen still opens it. Within a screen, what has the class
//   "advanced-only" is hidden in Simple (styles/shell.css).
//
//   The level is stored in <userData>/config.json as viewLevel
//   (main/screens.js). Anything that is not one of the two levels reads as
//   simple, and is refused when set. The names of the screens are those of
//   page/shell.js.
//
//   index.html loads this as a plain script (ViewLevel); main/screens.js and
//   the tests load it through module.exports.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

(function (root) {
    'use strict';

    const LEVELS = Object.freeze(['simple', 'advanced']);
    const SIMPLE_SCREENS = Object.freeze(['home', 'chat', 'models', 'connect', 'library', 'downloads', 'settings-all']);

    const validLevel = (v) => typeof v === 'string' && LEVELS.includes(v);
    const normaliseLevel = (v) => (validLevel(v) ? v : 'simple');

    function isVisible(level, screen) {
        return normaliseLevel(level) === 'advanced' || SIMPLE_SCREENS.includes(screen);
    }

    function startTab(level) {
        return normaliseLevel(level) === 'advanced' ? 'home' : 'chat';
    }

    const api = { LEVELS, SIMPLE_SCREENS, validLevel, normaliseLevel, isVisible, startTab };
    root.ViewLevel = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
