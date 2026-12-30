// =============================================================================
// FILE: launcher/test-e2e/egress-stand-in.js
// PURPOSE:
//   What the Coordinator answers to GET /egress, for the screen tests.
//   evil: something in the texts that a page must show as text.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const row = (destination, place, purpose, more) => ({ destination, place, purpose, data_class: '', requests: 0, failed: 0, bytes_sent: 0, bytes_received: 0, last_day: '2026-03-02', ...more });

module.exports = (evil = '') => ({
    days: 30,
    mode: { mode: 'cloud', name: 'Cloud', allows: { local: true, marketplace: true, external: true } },
    outside: 1204,
    more: 0,
    targets: [
        row(`api.example.org ${evil}`.trim(), 'outside', 'inference', { data_class: 'shareable', requests: 1200, failed: 3, bytes_sent: 4200000, bytes_received: 9100000 }),
        row('smtp.example.org', 'outside', 'mail.send', { requests: 4 }),
        row('erp.example.org', 'own', 'crm.leads.search', { requests: 57, failed: 1 }),
    ],
});
