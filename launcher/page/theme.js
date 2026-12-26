// =============================================================================
// FILE: launcher/page/theme.js
// PURPOSE:
//   Light or dark, as the computer is set or as the person chose in Settings.
//   The main process tells the browser which (nativeTheme), so all this has to
//   do is to follow it. It is loaded first: the page never flashes.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function () {
    const light = window.matchMedia('(prefers-color-scheme: light)');
    const follow = () => { document.documentElement.dataset.theme = light.matches ? 'light' : 'dark'; };
    light.addEventListener('change', follow);
    follow();
}());
