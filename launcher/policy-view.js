// =============================================================================
// FILE: launcher/policy-view.js
// PURPOSE:
//   Turns the NODE daemon's GET /v1/policy answer into what the Node panel
//   shows (#184): the operational mode and the API formats this NODE serves
//   from its local models, and the choices the person may make.
//
//   For an enrolled NODE the organisation's values (from its Coordinator)
//   are a ceiling. A format the organisation switched off is greyed out
//   with "Set by your organisation", and a mode looser than the
//   organisation's can't be chosen. The daemon enforces the same rule and
//   answers 409 to a looser value; this file only presents it.
//
//   index.html loads it as a plain script (PolicyView), before page.js;
//   main.js and the tests load it through module.exports.
// =============================================================================

(function (root) {
    'use strict';

    const MODES = [
        { value: 'sovereign', label: '🔴 100% Sovereign AI' },
        { value: 'hybrid', label: '🟡 Hybrid Mode' },
        { value: 'cloud', label: '🟢 Cloud' },
    ];
    const RANK = { sovereign: 0, hybrid: 1, cloud: 2 };
    const known = (m) => (Object.prototype.hasOwnProperty.call(RANK, m) ? m : 'sovereign');
    const labelOf = (m) => MODES.find((x) => x.value === known(m)).label;

    // Request formats served by this computer's own models. Nothing is sent
    // to OpenAI or Anthropic.
    const FORMATS = [
        { key: 'chat_completions', label: 'OpenAI Chat Completions (/v1/chat/completions)' },
        { key: 'responses', label: 'OpenAI Responses (/v1/responses)' },
        { key: 'messages', label: 'Anthropic Messages (/v1/messages)' },
    ];
    const SET_BY_ORG = 'Set by your organisation';

    const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);

    function policyView(r) {
        const d = r && r.success === true && isObj(r.data) ? r.data : null;
        const fmt = d && isObj(d.api_formats) ? d.api_formats : {};
        const enrolled = !!(d && d.enrolled === true);
        const org = enrolled && isObj(d.organisation) ? d.organisation : null;
        const orgFormats = org && isObj(org.api_formats) ? org.api_formats : {};
        const orgMode = org ? known(org.operational_mode) : null;
        const mode = known(d && d.operational_mode);

        let detail = enrolled
            ? 'This NODE follows its organisation (the Coordinator). You can make it stricter here, not looser.'
            : 'This NODE is not enrolled with a Coordinator: these settings are yours.';
        if (d && d.mode_lapsed === true) {
            detail += " This NODE hasn't heard from its Coordinator for a while, so it uses only the organisation's own computing until it does. Local models carry on serving.";
        }

        const modes = [];
        if (enrolled) modes.push({ value: '', label: 'Follow the organisation', disabled: false });
        for (const m of MODES) {
            const looser = enrolled && RANK[m.value] > RANK[orgMode];
            modes.push({ value: m.value, label: looser ? `${m.label} (${SET_BY_ORG})` : m.label, disabled: looser });
        }
        const localMode = d && isObj(d.local) && typeof d.local.operational_mode === 'string' ? d.local.operational_mode : '';
        const selectedMode = enrolled ? (RANK[localMode] !== undefined ? localMode : '') : known(localMode || mode);

        const formats = FORMATS.map((f) => {
            const locked = enrolled && orgFormats[f.key] !== true;
            return {
                key: f.key,
                label: f.label,
                on: fmt[f.key] === true,
                locked,
                note: locked ? `${SET_BY_ORG}: switched off` : '',
            };
        });

        return {
            ok: !!d,
            error: d ? '' : (r && r.error) || 'the NODE did not answer',
            enrolled,
            mode: { value: mode, label: labelOf(mode), detail },
            modes,
            selectedMode,
            formats,
        };
    }

    // The shape of a PUT /v1/policy body: a merge patch. A field left out
    // keeps its value; null removes the local limit; api_formats may name
    // some or all of the formats, each true or false.
    function validBody(b) {
        if (!isObj(b)) return false;
        for (const k of Object.keys(b)) if (k !== 'operational_mode' && k !== 'api_formats') return false;
        if ('operational_mode' in b && b.operational_mode !== null && RANK[b.operational_mode] === undefined) return false;
        if ('api_formats' in b && b.api_formats !== null) {
            const f = b.api_formats;
            if (!isObj(f)) return false;
            for (const k of Object.keys(f)) {
                if (!FORMATS.some((x) => x.key === k) || typeof f[k] !== 'boolean') return false;
            }
        }
        return true;
    }

    // The PUT /v1/policy body for the person's choices, or null if they are
    // not valid. "Follow the organisation" sends the mode as null, which
    // removes the local limit. A format the organisation switched off is
    // left out: the body is a merge patch, so the stored value is kept and
    // the organisation's value decides it; sending it as on would loosen
    // the organisation's policy and be refused.
    function settingsBody(view, choice) {
        if (!view || !isObj(choice) || !isObj(choice.formats)) return null;
        const body = {};
        if (choice.mode !== '') {
            if (RANK[choice.mode] === undefined) return null;
            body.operational_mode = choice.mode;
        } else if (view.enrolled) {
            body.operational_mode = null;
        } else {
            return null;
        }
        const f = {};
        for (const x of view.formats) {
            if (x.locked) continue;
            const v = choice.formats[x.key];
            if (typeof v !== 'boolean') return null;
            f[x.key] = v;
        }
        body.api_formats = f;
        return validBody(body) ? body : null;
    }

    const api = { policyView, settingsBody, validBody, FORMATS };
    root.PolicyView = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
