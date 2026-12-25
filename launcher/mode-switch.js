// =============================================================================
// FILE: launcher/mode-switch.js
// PURPOSE:
//   The three operational modes as three buttons (#428, ADR-045 decision 8):
//
//     🔴 100% Sovereign AI   🟡 Hybrid Mode   🟢 Cloud
//
//   The Launcher shows them on the Dashboard and in Settings, and the admin
//   console of the Coordinator shows the same panel (its image holds a copy
//   of this file and of mode-switch.css).
//
//   A stricter mode is one click. Before a looser one, the administrator
//   reads what may leave, where to and for whom (question). The Launcher asks
//   it in its main process (mode-control.js), where the page can't skip it;
//   the admin console asks in the panel.
//
//   What the Coordinator or the NODE answers becomes a view (fromCoordinator,
//   fromNode). What can't be read is an error, never shown as a mode. For a
//   computer of an organisation, the organisation's mode is the limit: a
//   looser one is locked, and its own mode means "follow it".
//
//   index.html and the admin console load this as a plain script
//   (ModeSwitch); mode-control.js and the tests load it with require.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

(function (root) {
    'use strict';

    // The documented modes, the strictest first. about(where): what the mode
    // means, on a button.
    const MODES = Object.freeze([
        {
            value: 'sovereign', icon: '🔴', name: '100% Sovereign AI',
            about: (own) => `Everything stays on ${own}. The GPU marketplace and outside AI services are off.`,
        },
        {
            value: 'hybrid', icon: '🟡', name: 'Hybrid Mode',
            about: (own) => `${capital(own)} first. When busy, requests can go to the GPU marketplace.`,
        },
        {
            value: 'cloud', icon: '🟢', name: 'Cloud',
            about: (own) => `${capital(own)} first, then the GPU marketplace, then the outside AI services that are allowed.`,
        },
    ].map(Object.freeze));

    const SCOPES = Object.freeze({
        organisation: { title: 'Operational mode of your organisation', own: "your organisation's own computers", leaves: 'your organisation' },
        computer: { title: 'Operational mode of this computer', own: 'this computer', leaves: 'this computer' },
    });
    const LOCKED = 'Set by your organisation';

    const capital = (text) => text[0].toUpperCase() + text.slice(1);
    const rank = (value) => MODES.findIndex((m) => m.value === value);
    const modeOf = (value) => MODES[rank(value)] || null;
    const names = (list) => (Array.isArray(list) ? list.filter((n) => typeof n === 'string' && n) : []);

    // -------------------------------------------------------------------------
    // What an answer means
    // -------------------------------------------------------------------------

    function view(scope, { mode, detail, connected, limit = 'cloud', send = (value) => value }) {
        const { title, own } = SCOPES[scope];
        return {
            ok: true, error: '', scope, title, mode, detail, connected,
            modes: MODES.map((m) => {
                const locked = rank(m.value) > rank(limit);
                return {
                    value: m.value, icon: m.icon, name: m.name, about: capital(m.about(own)), locked,
                    pressed: m.value === mode, note: locked ? LOCKED : '', send: send(m.value),
                };
            }),
        };
    }

    const unreadable = (scope, error) => ({
        ok: false, error: error || 'The mode could not be read.', scope, title: SCOPES[scope].title, mode: null, detail: '', connected: null, modes: [],
    });

    /** The view for the Coordinator's answer: { success, data } or { success: false, error }. */
    function fromCoordinator(r) {
        const d = r && r.success === true && r.data ? r.data : null;
        if (!d) return unreadable('organisation', r && r.error);
        if (!modeOf(d.mode)) return unreadable('organisation', "The Coordinator's answer was not a mode. Is it up to date?");
        const by = typeof d.changed_by_name === 'string' && d.changed_by_name ? ` by ${d.changed_by_name}` : '';
        const at = new Date(d.changed_at || NaN);
        const chosen = !Number.isNaN(at.getTime()) && (by || d.changed_by);
        const c = d.connected && typeof d.connected === 'object' ? d.connected : null;
        return view('organisation', {
            mode: d.mode,
            detail: chosen
                ? `Chosen${by} on ${at.toLocaleString([], { dateStyle: 'long', timeStyle: 'short' })}.`
                : 'A new installation starts in this mode.',
            connected: c && { marketplace: names(c.marketplace), external: names(c.external) },
        });
    }

    /** The view for a NODE: what PolicyView.policyView (policy-view.js) made of its answer. */
    function fromNode(v) {
        if (!v || !v.ok) return unreadable('computer', v && v.error);
        const limit = v.enrolled ? v.organisationMode : 'cloud';
        return view('computer', {
            mode: v.mode.value,
            detail: v.mode.detail,
            // Nothing outside can be connected to a NODE yet.
            connected: { marketplace: [], external: [] },
            limit,
            send: (value) => (v.enrolled && value === limit ? null : value),
        });
    }

    // -------------------------------------------------------------------------
    // The question before a looser mode
    // -------------------------------------------------------------------------

    /** What to ask before switching to a mode, or null when it isn't looser than the one in force. */
    function question(v, value) {
        const to = v.modes.find((m) => m.value === value);
        if (!to || to.locked) throw new Error(`${value} can't be chosen here`);
        if (rank(value) <= rank(v.mode)) return null;
        const { own, leaves } = SCOPES[v.scope];
        const cloud = value === 'cloud';
        const lines = [`When ${own} ${v.scope === 'computer' ? 'is' : 'are'} busy, requests can leave ${leaves} and go to the GPU marketplace${cloud ? ', and then to outside AI services' : ''}.`];
        if (v.connected) {
            const there = cloud ? [...v.connected.marketplace, ...v.connected.external] : v.connected.marketplace;
            lines.push(there.length
                ? `Connected now: ${there.join(', ')}.`
                : `Nothing outside is connected yet, so for now everything still stays on ${own}. Once something is, requests can go there without another question.`);
        } else {
            lines.push("The Coordinator didn't say what is connected. An update adds that.");
        }
        lines.push(v.scope === 'organisation'
            ? 'It applies to everyone in your organisation, from their next message.'
            : 'It applies from the next message.');
        return { title: `Switch to ${to.name}?`, lines, yes: `Switch to ${to.name}`, no: `Keep ${modeOf(v.mode).name}` };
    }

    // -------------------------------------------------------------------------
    // The panel
    // -------------------------------------------------------------------------

    /** An element with a class; what follows is what is in it. A string is set as text. */
    function el(tag, className, ...inside) {
        const e = document.createElement(tag);
        if (className) e.className = className;
        e.append(...inside.filter((x) => x !== null && x !== ''));
        return e;
    }

    /**
     * The panel with the three buttons.
     *   read()              a promise of the view
     *   change(mode, view)  changes the mode: a promise of { success, error, cancelled }.
     *                       mode is what to store: null means "follow the organisation".
     *   asks                true when change() asks the question itself
     * The returned element has refresh(), which reads the mode again.
     */
    function panel({ read, change, asks = false }) {
        const title = el('h3', 'mode-switch-title', 'Operational mode');
        const detail = el('p', 'mode-switch-detail', 'Loading…');
        const buttons = el('div', 'mode-switch-buttons');
        const asking = el('div', 'mode-switch-question');
        const status = el('p', 'mode-switch-status');
        buttons.setAttribute('role', 'group');
        asking.hidden = true;
        status.setAttribute('role', 'status');
        const box = el('section', 'card mode-switch', title, detail, buttons, asking, status);
        box.setAttribute('aria-label', 'Operational mode');

        const say = (text, failed = false) => {
            status.textContent = text;
            status.classList.toggle('failed', failed);
        };
        const busy = (is) => { for (const b of buttons.children) b.disabled = is || b.dataset.locked === 'true'; };

        function draw(v) {
            title.textContent = v.title;
            detail.textContent = v.ok ? v.detail : v.error;
            detail.classList.toggle('failed', !v.ok);
            asking.hidden = true;
            asking.replaceChildren();
            buttons.setAttribute('aria-label', v.title);
            buttons.replaceChildren(...v.modes.map((m) => {
                const b = el('button', 'mode-switch-button',
                    el('span', 'mode-switch-name', `${m.icon} ${m.name}`),
                    el('span', 'mode-switch-about', m.about),
                    el('span', 'mode-switch-note', m.pressed ? '✓ In force' : m.note));
                b.type = 'button';
                b.dataset.mode = m.value;
                b.dataset.locked = String(m.locked);
                b.disabled = m.locked;
                b.setAttribute('aria-pressed', String(m.pressed));
                b.addEventListener('click', () => { if (!m.pressed) press(v, m, b); });
                return b;
            }));
            if (!v.ok) {
                const again = el('button', 'btn btn-secondary', 'Try again');
                again.type = 'button';
                again.addEventListener('click', refresh);
                buttons.replaceChildren(again);
            }
        }

        async function press(v, m, button) {
            say('');
            const q = asks ? null : question(v, m.value);
            if (q && !(await ask(q))) {
                button.focus();
                return;
            }
            busy(true);
            let r;
            try { r = await change(m.send, v, m.value); } catch (e) { r = { success: false, error: e.message }; }
            await refresh();
            if (r && r.success) say(`Switched to ${m.icon} ${m.name}. It applies from the next message, also in conversations that are open.`);
            else if (!r || !r.cancelled) say(`Not switched: ${(r && r.error) || 'unknown error'}`, true);
        }

        /** The question in the panel: a promise of true (switch) or false (keep). */
        function ask(q) {
            const yes = el('button', 'btn btn-primary', q.yes);
            const no = el('button', 'btn btn-secondary', q.no);
            yes.type = no.type = 'button';
            asking.replaceChildren(el('h4', '', q.title), ...q.lines.map((line) => el('p', '', line)), el('div', 'mode-switch-answers', yes, no));
            asking.hidden = false;
            busy(true);
            no.focus(); // the answer that changes nothing
            return new Promise((resolve) => {
                const answer = (value) => {
                    asking.onkeydown = null;
                    asking.hidden = true;
                    busy(false);
                    resolve(value);
                };
                yes.addEventListener('click', () => answer(true));
                no.addEventListener('click', () => answer(false));
                asking.onkeydown = (e) => { if (e.key === 'Escape') answer(false); };
            });
        }

        async function refresh() {
            let v;
            try { v = await read(); } catch (e) { v = unreadable('organisation', e.message); }
            draw(v);
        }

        box.refresh = refresh;
        refresh();
        return box;
    }

    const api = { MODES, fromCoordinator, fromNode, question, panel };
    root.ModeSwitch = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
