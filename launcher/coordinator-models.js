// =============================================================================
// FILE: launcher/coordinator-models.js
// PURPOSE:
//   The models that this computer can get from its Coordinator (#617, ADR-048
//   decision 5), as a part of the catalogue on the Models screen.
//
//   A model of our catalogue that the Coordinator has gets one more place to
//   come from, the first one. Any other model of the Coordinator becomes an
//   entry of its own. When the organisation gets models from its Coordinator
//   only, the other places are left out for these.
//
//   The main process uses it. The NODE asks the Coordinator and checks the
//   SHA-256 of what arrives.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { COORDINATOR, siteLabel } = require('./download-sites');

const OWN = 'coordinator:'; // the id of an entry that our catalogue doesn't have
const SHA256 = /^[0-9a-f]{64}$/;
const SOURCE = { id: COORDINATOR, label: siteLabel(COORDINATOR) };

/** The models in the NODE's answer that have what an entry needs. */
const usable = (answer) => (Array.isArray(answer && answer.models) ? answer.models : [])
    .filter((m) => m && SHA256.test(m.sha256) && typeof m.filename === 'string' && m.size_bytes > 0);

/** The offered model that an entry stands for, by the entry's id. */
function offerOf(offers, id, catalogueEntry) {
    const sha256 = catalogueEntry ? catalogueEntry.sha256 : String(id).startsWith(OWN) ? String(id).slice(OWN.length) : '';
    return offers.find((m) => m.sha256 === sha256) || null;
}

/** Our catalogue with the Coordinator's models. only: nothing else is allowed. */
function join(entries, offers, only) {
    const ours = entries.map((e) => (offers.some((m) => m.sha256 === e.sha256)
        ? { ...e, atCoordinator: true, sources: only ? [SOURCE] : [SOURCE, ...e.sources] } : e));
    const known = new Set(entries.map((e) => e.sha256));
    const more = offers.filter((m) => !known.has(m.sha256)).map((m) => ({
        id: OWN + m.sha256, name: String(m.name || m.filename), quant: String(m.quant || ''), filename: m.filename, sha256: m.sha256,
        maker: '', about: 'A model of your organisation.', licence: String(m.licence || ''), verified: true, recommended: false,
        approx_size_bytes: m.size_bytes, atCoordinator: true, sources: [SOURCE],
    }));
    return [...ours, ...more];
}

module.exports = { usable, offerOf, join };
