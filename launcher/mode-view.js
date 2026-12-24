// =============================================================================
// FILE: launcher/mode-view.js
// PURPOSE:
//   Turns the NODE daemon's GET /health answer into the operational mode the
//   Node panel shows (#185, ADR-045 decision 8). index.html loads it as a
//   plain script (ModeView), before page.js; the tests load it through
//   module.exports.
//
//   The three modes and their names are the documented ones:
//     sovereign  🔴 100% Sovereign AI
//     hybrid     🟡 Hybrid Mode
//     cloud      🟢 Cloud
//
//   An enrolled NODE follows its Coordinator's mode, so the panel says "Set
//   by your organisation" and offers no control here. A NODE on its own uses
//   only this computer. Anything unclear (no answer, an unknown mode) is
//   shown as 100% Sovereign AI, never as a looser mode.
//
//   welcomeLine is the first-run welcome's sentence about where questions
//   and files go (#302), from the same answer. It promises nothing when the
//   mode could not be read.
// =============================================================================

(function (root) {
    'use strict';

    const LABELS = {
        sovereign: '🔴 100% Sovereign AI',
        hybrid: '🟡 Hybrid Mode',
        cloud: '🟢 Cloud',
    };
    const known = (m) => (Object.prototype.hasOwnProperty.call(LABELS, m) ? m : 'sovereign');

    function modeView(r) {
        const c = r && r.success === true && r.data && typeof r.data === 'object' ? r.data.coordinator : null;
        if (!c || typeof c !== 'object' || c.enrolled !== true) {
            return {
                mode: 'sovereign',
                label: LABELS.sovereign,
                setByOrganisation: false,
                detail: 'This NODE is not enrolled with a Coordinator: it uses only this computer.',
            };
        }
        const mode = known(c.operational_mode);
        const sent = c.mode_from_coordinator;
        let detail = 'Set by your organisation (the Coordinator).';
        if (mode === 'sovereign' && typeof sent === 'string' && known(sent) !== 'sovereign') {
            detail += " This NODE hasn't heard from its Coordinator for a while, so it uses only the organisation's own computing until it does.";
        }
        return { mode, label: LABELS[mode], setByOrganisation: true, detail };
    }

    const GOES = {
        sovereign: 'your questions and files stay on computers your organisation runs.',
        hybrid: "your organisation's own computers come first. When they are busy, work can go to the GPU marketplace.",
        cloud: "your organisation's own computers come first, then the GPU marketplace, then the outside AI services it allows.",
    };

    function welcomeLine(r) {
        const c = r && r.success === true && r.data && typeof r.data === 'object' ? r.data.coordinator : null;
        if (!c || typeof c !== 'object') {
            return 'The privacy mode could not be read, because the NODE did not answer. The Node panel shows it once the NODE runs.';
        }
        const v = modeView(r);
        if (!v.setByOrganisation) return `${v.label}: your questions and files stay on this computer.`;
        return `${v.label}, set by your organisation: ${GOES[v.mode]}`;
    }

    const api = { modeView, welcomeLine };
    root.ModeView = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
