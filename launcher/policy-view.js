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
//   The mode itself is shown and changed with three buttons, which take what
//   they need from here (mode-switch.js).
//
//   chatsView() is about the chats saved on this computer (#644): who decides
//   how long they are kept, and that in words.
//
//   unloadView() is how long a model stays loaded without a question, and
//   awakeView() whether the computer stays awake while the NODE works (#173).
//   pauseUntil(), pauseText() the pause: what the NODE is told, and what it says (#173).
//
//   index.html loads it as a plain script (PolicyView);
//   the main process and the tests load it through module.exports.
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
            organisationMode: orgMode,
            mode: { value: mode, label: labelOf(mode), detail },
            modes,
            selectedMode,
            formats,
        };
    }

    // ─── The chats saved on this computer ───
    const CHAT_TIMES = [[0, 'Never'], [30, '30 days'], [90, '90 days'], [183, '6 months'], [365, '1 year']];
    const wholeDays = (n) => Number.isInteger(n) && n >= 0 && n <= 36500;
    /** A number of days as people say it. */
    const length = (n) => ((n && CHAT_TIMES.find(([days]) => days === n)) || [0, `${n} ${n === 1 ? 'day' : 'days'}`])[1];

    /** The organisation's rule for chats, in sentences. */
    function chatRule(rule) {
        const { keep_days: keep, delete_days: remove, people_delete: people, hold } = isObj(rule) ? rule : {};
        const theirs = {
            yes: keep ? '' : 'You can delete them.',
            list: 'You can take them off your list; your organisation keeps them.',
            no: 'You can\'t delete them.',
        }[people];
        if (theirs === undefined) return 'The rule isn\'t known now. Until it is, no chat is removed.';
        return [
            hold ? 'No chat is removed at present.' : [keep && `Chats are kept for at least ${length(keep)}.`,
                remove && `${keep ? 'They' : 'Chats'} are deleted ${length(Math.max(remove, keep || 0))} after the last message.`].filter(Boolean).join(' '),
            theirs || `What you delete is removed after ${length(keep)}.`,
        ].filter(Boolean).join(' ');
    }

    /**
     * r: the answer of GET /v1/policy. days: how long after its last message a
     * chat is deleted, 0 is never. locked: the organisation decides, and rule
     * says what. unsaved: whether a chat may be kept nowhere; not while the
     * NODE doesn't say so.
     */
    function chatsView(r) {
        const d = r && r.success === true && isObj(r.data) ? r.data : {};
        const c = isObj(d.chats) ? d.chats : null;
        const locked = !!c && c.set_by_organisation === true;
        return {
            ok: !!c,
            days: c && wholeDays(c.delete_days) ? c.delete_days : 0,
            locked,
            rule: locked ? chatRule(isObj(d.organisation) ? d.organisation.chats : null) : '',
            unsaved: !!c && c.unsaved_allowed === true,
        };
    }

    // ─── How long a model stays loaded without a question ───
    const UNLOAD_TIMES = [[5, '5 minutes'], [15, '15 minutes'], [60, '1 hour'], [240, '4 hours'], [0, 'Never']];
    const wholeMinutes = (n) => n === 0 || (Number.isInteger(n) && n >= 5 && n <= 1440);

    /** r: the answer of GET /v1/policy. times: the choices, with the one that counts now. */
    function unloadView(r) {
        const minutes = r && r.success === true && isObj(r.data) ? r.data.unload_after_minutes : undefined;
        const ok = wholeMinutes(minutes);
        const known = !ok || UNLOAD_TIMES.some(([n]) => n === minutes);
        return { ok, minutes: ok ? minutes : null, times: known ? UNLOAD_TIMES : [...UNLOAD_TIMES, [minutes, `${minutes} minutes`]] };
    }

    // ─── How hot the graphics card may get (#173) ───
    const HEATS = [60, 65, 70, 75, 80, 85];
    const wholeHeat = (n) => Number.isInteger(n) && n >= 60 && n <= 85;

    /** r: the answer of GET /v1/policy. limits: the choices, with the one that counts now. */
    function heatView(r) {
        const limit = r && r.success === true && isObj(r.data) ? r.data.temperature_limit : undefined;
        const ok = wholeHeat(limit);
        const all = !ok || HEATS.includes(limit) ? HEATS : [...HEATS, limit].sort((a, b) => a - b);
        return { ok, limit: ok ? limit : null, limits: all.map((n) => [n, `${n} °C`]) };
    }

    /** What Home says while the card is too hot, '' when it isn't. health: the NODE's /health. */
    function heatText(health) {
        const hot = health && health.too_hot;
        if (!isObj(hot) || !Number.isInteger(hot.degrees) || !Number.isInteger(hot.limit)) return '';
        return `The graphics card is at ${hot.degrees} °C, and the limit is ${hot.limit} °C. NETTRADES answers again by itself when it is at ${hot.limit - 10} °C. If this happens often, clean the fans and give the computer more air.`;
    }

    /** Whether the computer stays awake while the NODE works. on is null when the NODE doesn't say. */
    function awakeView(r) {
        const on = r && r.success === true && isObj(r.data) ? r.data.stay_awake : undefined;
        return { ok: typeof on === 'boolean', on: typeof on === 'boolean' ? on : null };
    }

    /** Whether this computer answers for other people (#611). health: the NODE's /health. Null when that is no question here. */
    function othersView(r, health) {
        const now = health && health.answers_others;
        const on = r && r.success === true && isObj(r.data) ? r.data.answer_others : undefined;
        if (!isObj(now) || typeof on !== 'boolean') return null;
        const allowed = Boolean(health.coordinator && health.coordinator.answers);
        const says = !allowed ? 'Your administrator hasn\'t turned this on for this computer, so it answers nobody else.'
            : { refused: 'It answers nobody else.', no_model: 'No model is loaded, so it doesn\'t answer now.', not_ours: 'The model that is loaded isn\'t one of your organisation\'s, so it doesn\'t answer now.', busy: health.too_hot ? 'The graphics card is too hot, so it takes no question now.' : 'You use the model or have paused it, so it takes no question now.', waiting: 'It is ready for a question.', answering: now.now > 1 ? `It is answering ${now.now} people now.` : 'It is answering a question now.', no_contact: 'The Coordinator can\'t be reached now.' }[now.state] || '';
        // The administrator named a model that is loaded here with nobody at it (#939).
        const keeps = allowed && on && health.keeps_ready ? ' Your administrator has this computer keep a model ready, when you use none.' : '';
        const n = Number.isInteger(now.answered) ? now.answered : 0;
        return { on, allowed, says: `${says}${keeps}${n ? ` Answered since the NODE started: ${n}.` : ''}` };
    }

    // ─── When nobody is at the computer (#173) ───
    const AWAY_TIMES = [[5, '5 minutes'], [15, '15 minutes'], [30, '30 minutes'], [60, '1 hour'], [120, '2 hours']];
    const wholeAway = (n) => Number.isInteger(n) && n >= 5 && n <= 120;

    /** r: the answer of GET /v1/policy. times: the choices, with the one that counts now. */
    function awayView(r) {
        const minutes = r && r.success === true && isObj(r.data) ? r.data.away_after_minutes : undefined;
        const ok = wholeAway(minutes);
        const known = !ok || AWAY_TIMES.some(([n]) => n === minutes);
        return { ok, minutes: ok ? minutes : null, times: known ? AWAY_TIMES : [...AWAY_TIMES, [minutes, `${minutes} minutes`]].sort((a, b) => a[0] - b[0]) };
    }

    // ─── Pause: the computer is wanted for something else ───
    const PAUSES = [['hour', 'For 1 hour'], ['tomorrow', 'Until tomorrow, 06:00'], ['resumed', 'Until I continue']];

    /** What the NODE is told for one of PAUSES; null: go on. */
    function pauseUntil(which, now = new Date()) {
        if (which === 'hour') return new Date(now.getTime() + 3600000).toISOString();
        if (which === 'tomorrow') return new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 6).toISOString();
        return which === 'resumed' ? 'resumed' : null;
    }

    /** until: paused_until of /health. In words, '' when the NODE isn't paused. */
    function pauseText(until, now = new Date()) {
        if (until === 'resumed') return 'until you continue';
        const end = new Date(until || NaN);
        if (!(end > now)) return '';
        const time = end.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        return end.toDateString() === now.toDateString() ? `until ${time}` : `until ${end.toLocaleDateString([], { weekday: 'long' })}, ${time}`;
    }

    // The shape of a PUT /v1/policy body: a merge patch. A field left out
    // keeps its value; null removes the local limit; api_formats may name
    // some or all of the formats, each true or false.
    function validBody(b) {
        if (!isObj(b)) return false;
        for (const k of Object.keys(b)) if (!['operational_mode', 'api_formats', 'chat_delete_days', 'unload_after_minutes', 'temperature_limit', 'away_after_minutes', 'stay_awake', 'answer_others', 'paused_until'].includes(k)) return false;
        if ('chat_delete_days' in b && b.chat_delete_days !== null && !wholeDays(b.chat_delete_days)) return false;
        if ('unload_after_minutes' in b && b.unload_after_minutes !== null && !wholeMinutes(b.unload_after_minutes)) return false;
        if ('temperature_limit' in b && b.temperature_limit !== null && !wholeHeat(b.temperature_limit)) return false;
        if ('away_after_minutes' in b && b.away_after_minutes !== null && !wholeAway(b.away_after_minutes)) return false;
        if ('stay_awake' in b && b.stay_awake !== null && typeof b.stay_awake !== 'boolean') return false;
        if ('answer_others' in b && b.answer_others !== null && typeof b.answer_others !== 'boolean') return false;
        if ('paused_until' in b && b.paused_until !== null && b.paused_until !== 'resumed' && !(typeof b.paused_until === 'string' && /^\d{4}-\d\d-\d\dT[\d:.]+Z$/.test(b.paused_until) && !Number.isNaN(Date.parse(b.paused_until)))) return false;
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

    // The PUT /v1/policy body for the person's choice of formats, or null if
    // it is not valid. A format the organisation switched off is left out:
    // the body is a merge patch, so the stored value is kept and the
    // organisation's value decides it; sending it as on would loosen the
    // organisation's policy and be refused. The mode is changed on its own
    // (mode-control.js).
    function formatsBody(view, formats) {
        if (!view || !isObj(formats)) return null;
        const f = {};
        for (const x of view.formats) {
            if (x.locked) continue;
            if (typeof formats[x.key] !== 'boolean') return null;
            f[x.key] = formats[x.key];
        }
        return { api_formats: f };
    }

    const api = { policyView, formatsBody, validBody, FORMATS, chatsView, chatRule, CHAT_TIMES, chatTime: length, unloadView, heatView, heatText, awakeView, othersView, awayView, PAUSES, pauseUntil, pauseText };
    root.PolicyView = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
