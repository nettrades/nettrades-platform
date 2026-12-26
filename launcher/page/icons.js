// =============================================================================
// FILE: launcher/page/icons.js
// PURPOSE:
//   The Launcher's icons: lines of one weight, in the colour of the text beside
//   them. icon('home') is an <svg>, hidden from screen readers, because the
//   words beside it say the same.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* exported icon */

const ICONS = {
    home: 'M3 11.5 12 4l9 7.5 M5.5 9.8V20h13V9.8 M10 20v-5.5h4V20',
    chat: 'M4 5h16v11H11l-4.5 4v-4H4z M8 9.2h8 M8 12.2h5',
    models: 'M12 3l8 4.5v9L12 21l-8-4.5v-9z M4 7.5l8 4.5 8-4.5 M12 12v9',
    plug: 'M9 3v5 M15 3v5 M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0z M12 17v4',
    library: 'M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z',
    computers: 'M3 5h18v11H3z M9 20h6 M12 16v4',
    organisation: 'M5 21V4h9v17 M14 9h5v12 M3 21h18 M8 8h3 M8 12h3 M8 16h3',
    download: 'M12 4v11 M7 10.5l5 5 5-5 M4.5 20h15',
    settings: 'M4 7h9 M17 7h3 M4 17h3 M11 17h9 M15 5v4 M9 15v4 M13 7h4 M7 17h4',
    search: 'M10.5 4a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13z M15.5 15.5L20 20',
    alert: 'M12 4l9 16H3z M12 10v4.5 M12 17.3v.2',
    check: 'M5 12.5l4.5 4.5L19 7',
    shield: 'M12 3l8 3v5.5c0 5-3.4 8.2-8 9.5-4.6-1.3-8-4.5-8-9.5V6z M8.8 12l2.3 2.3 4.2-4.4',
    refresh: 'M19.5 12a7.5 7.5 0 1 1-2.3-5.4 M19.5 4v4h-4',
    chip: 'M7 7h10v10H7z M10 3.5V7 M14 3.5V7 M10 17v3.5 M14 17v3.5 M3.5 10H7 M3.5 14H7 M17 10h3.5 M17 14h3.5',
};

function icon(name, className = 'icon') {
    const SVG = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('class', className);
    svg.setAttribute('aria-hidden', 'true');
    const line = document.createElementNS(SVG, 'path');
    line.setAttribute('d', ICONS[name]);
    svg.append(line);
    return svg;
}
