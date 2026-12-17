// =============================================================================
// FILE: launcher/selling-view.js
// PURPOSE:
//   Turns the NODE daemon's answer to GET /v1/selling/eligibility (#214)
//   into what the Launcher's "Can this computer be sold?" panel shows
//   (#218). index.html loads it as a plain script (SellingView), before
//   page.js, whose renderNodeSellingSection() uses it; the tests load it
//   through module.exports.
//
//   The panel has four states:
//     greyed   - a technology limit rules the computer out for good: it
//                isn't Linux (Windows, macOS) or has a GPU gVisor can't
//                sandbox. Nothing to fix, so no hints.
//     not-yet  - the computer is supported but a rule fails; the reasons
//                say what to fix.
//     yes      - every rule passes (can_sell and supported both true, and
//                no reasons).
//     unknown  - no answer, an error, or an answer that doesn't have the
//                expected shape. Greyed out too, never "Yes".
//
//   By default, and whenever in doubt, selling can't be turned on
//   (canTurnOn false). Even "yes" only says the computer qualifies:
//   turning selling on comes with #205.
// =============================================================================

(function (root) {
    'use strict';

    const UNKNOWN = {
        state: 'unknown',
        canTurnOn: false,
        showFixes: false,
        title: "Can't check now",
        detail: 'The NODE did not answer the check. Selling stays off.',
        reasons: [],
    };

    function viewOf(r) {
        if (!r || r.success !== true || !r.data || typeof r.data !== 'object') return { ...UNKNOWN };
        const d = r.data;
        if (typeof d.can_sell !== 'boolean' || typeof d.supported !== 'boolean') return { ...UNKNOWN };
        if (d.reasons !== undefined && !Array.isArray(d.reasons)) return { ...UNKNOWN };
        const list = Array.isArray(d.reasons) ? d.reasons : [];
        const reasons = list.map((x) => String(x && x.message !== undefined ? x.message : ''));

        if (!d.supported) {
            return {
                state: 'greyed',
                canTurnOn: false,
                showFixes: false,
                title: "This computer can't be sold",
                detail: "gVisor, which protects buyers' work, doesn't support this computer. "
                    + 'Only Linux computers with NVIDIA GPUs on the tested list, or with no GPU, can be sold.',
                reasons,
            };
        }
        if (d.can_sell && reasons.length === 0) {
            return {
                state: 'yes',
                canTurnOn: false, // selling itself comes with #205
                showFixes: false,
                title: 'This computer can be sold',
                detail: 'It meets every rule. Selling is off until the administrator turns it on.',
                reasons: [],
            };
        }
        return {
            state: 'not-yet',
            canTurnOn: false,
            showFixes: true,
            title: 'Not yet',
            detail: 'This computer could be sold once these are fixed:',
            reasons,
        };
    }

    const api = { viewOf };
    root.SellingView = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
