// =============================================================================
// FILE: launcher/test/models-admin.test.js
// PURPOSE:
//   The models on the server (models-admin.js): what the page says about a
//   model and about an order. The panel itself runs in test-e2e/web-models.js,
//   and has words for every reason that the server's program knows.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { WHY, fits, left, said, uses } = require('../models-admin');

test('every reason of the server has words', () => {
    const program = fs.readFileSync(path.join(__dirname, '../../scripts/model-console.py'), 'utf8');
    const codes = new Set([...program.matchAll(/Failed\("([a-z_]+)"/g)].map((m) => m[1]));
    assert.ok(codes.size > 8);
    for (const code of codes) if (!['other', 'unknown_order'].includes(code)) assert.ok(WHY[code], code);
});

test('where a model fits', () => {
    const pc = (gb, role = 'rpc_worker') => ({ role, vram_total_mb: gb * 1024 });
    const GB = 1024 ** 3;
    assert.equal(fits(10 * GB, []), '');
    assert.equal(fits(10 * GB, [pc(64, 'worker')]), '');
    assert.equal(fits(10 * GB, [pc(12)]), 'fits one of your GPU workers');
    assert.equal(fits(11 * GB, [pc(12), pc(12)]), 'fits a cluster of your GPU workers');
    assert.match(fits(40 * GB, [pc(12), pc(12)]), /^needs .* GB; your GPU workers have 25\.8 GB together$/);
});

test('how long it takes', () => {
    const going = (speed) => ({ bytes: 1e9, size: 10e9, speed });
    assert.equal(left(going(null)), '');
    assert.equal(left(going(1e9)), 'less than a minute left');
    assert.equal(left(going(10e6)), 'about 15 min left');
    assert.equal(left(going(0.5e6)), 'about 5 hours left');
});

test('who uses a model, and what an order did', () => {
    assert.deepEqual(uses({ cluster: null, used_by: [] }), []);
    assert.deepEqual(uses({ cluster: 'office', used_by: ['engine', 'new'] }), ['the cluster office', "the server's own engine", 'new']);
    assert.equal(said({ ok: true, what: 'get' }), null);
    assert.deepEqual(said({ ok: true, what: 'delete', model: 'a.gguf' }), ['a.gguf is deleted.', false]);
    assert.deepEqual(said({ ok: false, code: 'in_use', detail: 'office' }), ['Not done. It is in use, so it was left there. (office)', true]);
    assert.deepEqual(said({ ok: false, code: 'new' }), ["Not done. It didn't work.", true]);
});
