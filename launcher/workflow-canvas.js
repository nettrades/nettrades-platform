// =============================================================================
// FILE: launcher/workflow-canvas.js
// PURPOSE:
//   The picture of a workflow (#977): cards from left to right, with lines that
//   are drawn by themselves. For workflows-admin.js:
//
//     const canvas = WorkflowCanvas.make({ select, open, add, move, command });
//     canvas.draw(workflow, { selected, wrong, states, locked, about });
//     canvas.fit();
//
//   HOW IT IS MADE. The cards are ordinary parts of the page in nested lists, in
//   the order in which they are done, so a screen reader reads the workflow as an
//   outline, and every text is a text. The lines are one SVG below them. Both are
//   inside one box (the "world"), and moving around or zooming only changes the
//   transform of that box. workflow-outline.js says where everything goes.
//
//   WITH THE MOUSE: drag the background to move around, Ctrl and the wheel to
//   zoom to where the pointer is, drag a card to another +, press a + to add.
//   WITH THE KEYBOARD: arrows go from card to card, Alt and the arrows move the
//   step, Enter opens it, + adds one after it, Delete deletes it.
//   WITH FINGERS: one moves around, two zoom.
//
//   Nothing is read from the page's text, and every name is set as text (dom.js).
//   The image of the web pages holds a copy of this file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, WorkflowOutline */
/* exported WorkflowCanvas */

(function (root) {
    'use strict';

    const SVG = 'http://www.w3.org/2000/svg';
    const LEAST = 0.3;
    const MOST = 1.8;
    const NEAR = 90; // how near to a + a card has to be to go there
    // Lines of one weight on a field of 24, in the colour of the card.
    const ICONS = {
        ask: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z M18.5 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z',
        documents: 'M6 3h8l4 4v6 M14 3v4h4 M6 3v18h5 M15.5 14a3 3 0 1 1 0 6 3 3 0 0 1 0-6z M17.7 19.2L20.5 22',
        system: 'M9 3v5 M15 3v5 M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0z M12 17v4',
        if: 'M4 12h5 M9 12c4 0 3-6 8-6h3 M9 12c4 0 3 6 8 6h3 M17.5 3.5L20 6l-2.5 2.5 M17.5 15.5L20 18l-2.5 2.5',
        for_each: 'M17 3l3 3-3 3 M4 11.5V10a4 4 0 0 1 4-4h12 M7 21l-3-3 3-3 M20 12.5V14a4 4 0 0 1-4 4H4',
        start: 'M8 5.5v13l10.5-6.5z',
        end: 'M5 12.5l4.5 4.5L19 7',
        // The buttons below the picture.
        smaller: 'M6 12h12',
        larger: 'M6 12h12 M12 6v12',
        fit: 'M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5 M9 12h6 M12 9v6',
        undo: 'M8 5L4 9l4 4 M4 9h10a5.5 5.5 0 0 1 0 11h-4',
        redo: 'M16 5l4 4-4 4 M20 9H10a5.5 5.5 0 0 0 0 11h4',
        whole: 'M14 4h6v6 M20 4l-7 7 M10 20H4v-6 M4 20l7-7',
        other: 'M9 9a3 3 0 1 1 4 2.8c-.8.3-1 .9-1 1.7v.5 M12 17.5v.1',
    };
    const SAYS = { waiting: 'Waiting', running: 'Running', done: 'Done', failed: 'Failed', stopped: 'Stopped' };

    function drawn(name, attributes) {
        const el = document.createElementNS(SVG, name);
        for (const [k, v] of Object.entries(attributes)) el.setAttribute(k, v);
        return el;
    }

    function icon(kind) {
        const svg = drawn('svg', { viewBox: '0 0 24 24', class: 'workflow-icon', 'aria-hidden': 'true' });
        svg.append(drawn('path', { d: ICONS[kind] || ICONS.other }));
        return svg;
    }

    const at = (el, { x, y, w, h: high }) => Object.assign(el.style, { left: `${x}px`, top: `${y}px`, ...(w && { width: `${w}px`, height: `${high}px` }) });

    /**
     * select(id), open(id): a card was chosen, or opened to change it.
     * add(place, el): a + was pressed; el is where a list of kinds can open.
     * move(id, place): a card goes there. start(): the first mark was pressed.
     * command(name, id): 'delete', 'earlier', 'later' or 'add', from the keyboard.
     */
    function make({ select, open, add, move, start, command }) {
        const world = h('div', { class: 'workflow-world' });
        const view = h('div', { class: 'workflow-view', role: 'application', 'aria-label': 'Picture of the workflow. Arrows go from step to step, Enter opens one.' }, world);
        const look = { x: 0, y: 0, zoom: 1 };
        let plan = null;
        let shown = {};
        let places = []; // the + signs: { place, x, y, el }
        let zoomed = () => {};
        // How the picture fits into the window: 'begin' or 'all' (fit), until somebody
        // moves around. Then neither a change nor a new size of the window moves it.
        let fitted = 'begin';

        // ---- Moving around ---------------------------------------------------
        function turn() {
            world.style.transform = `translate(${look.x}px, ${look.y}px) scale(${look.zoom})`;
            // The dots of the background go along.
            const step = 22 * look.zoom * (look.zoom < 0.55 ? 2 : 1);
            view.style.backgroundSize = `${step}px ${step}px`;
            view.style.backgroundPosition = `${look.x}px ${look.y}px`;
            zoomed(look.zoom);
        }
        /** Zooms so that what is at this point of the window stays there. */
        function zoom(factor, x = view.clientWidth / 2, y = view.clientHeight / 2) {
            const next = Math.min(MOST, Math.max(LEAST, look.zoom * factor));
            look.x = x - (x - look.x) * (next / look.zoom);
            look.y = y - (y - look.y) * (next / look.zoom);
            look.zoom = next;
            fitted = '';
            turn();
        }
        /** Everything in the window, and never larger than it is. 'begin', as a workflow
         *  is opened: a long one shows its beginning, large enough to read. */
        function fit(how) {
            if (!plan || !view.clientWidth) return;
            const room = 28;
            const all = Math.min(1, (view.clientWidth - room * 2) / plan.w, (view.clientHeight - room * 2) / plan.h);
            look.zoom = how === 'begin' && all < 0.55 ? 0.75 : Math.max(LEAST, all);
            look.x = plan.w * look.zoom > view.clientWidth - room ? room : (view.clientWidth - plan.w * look.zoom) / 2;
            look.y = (view.clientHeight - plan.h * look.zoom) / 2;
            fitted = how;
            turn();
        }
        function show(card) {
            const room = 60;
            const [x, y] = [look.x + card.x * look.zoom, look.y + card.y * look.zoom];
            const [w, high] = [Math.min(card.w, 300) * look.zoom, Math.min(card.h, 200) * look.zoom];
            if (x < room) look.x += room - x;
            else if (x + w > view.clientWidth - room) look.x -= x + w - view.clientWidth + room;
            if (y < room) look.y += room - y;
            else if (y + high > view.clientHeight - room) look.y -= y + high - view.clientHeight + room;
            turn();
        }

        const here = (e) => { const r = view.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
        view.addEventListener('wheel', (e) => {
            e.preventDefault();
            const { x, y } = here(e);
            if (e.ctrlKey || e.metaKey) { zoom(Math.exp(-Math.max(-60, Math.min(60, e.deltaY)) * 0.006), x, y); return; }
            look.x -= e.shiftKey ? e.deltaY : e.deltaX;
            look.y -= e.shiftKey ? 0 : e.deltaY;
            fitted = '';
            turn();
        }, { passive: false });

        // ---- Fingers, the mouse, and a card that is dragged -------------------
        const fingers = new Map();
        let drag = null; // { id, el, ghost, from, near }
        let dropped = false; // a drag has just ended, and its click may still come

        // The window is listened to only while something is pressed: then a drag goes
        // on outside the picture, and nothing stays behind when the page is gone.
        const during = { pointermove: moved, pointerup: released, pointercancel: released };
        const listen = (on) => { for (const [name, what] of Object.entries(during)) window[on ? 'addEventListener' : 'removeEventListener'](name, what); };

        view.addEventListener('pointerdown', (e) => {
            dropped = false;
            if (e.button > 1 || e.target.closest('.workflow-add, .workflow-end')) return;
            const point = here(e);
            if (!fingers.size) listen(true);
            fingers.set(e.pointerId, point);
            const card = e.target.closest('[data-step]');
            if (card && e.button === 0 && !shown.locked && fingers.size === 1) drag = { id: card.dataset.step, el: card, from: point, near: null, ghost: null };
            else if (fingers.size > 1) letGo();
            if (!card) select(null);
        });
        function moved(e) {
            const before = fingers.get(e.pointerId);
            if (!before) return;
            const point = here(e);
            if (drag) { dragged(point, e); fingers.set(e.pointerId, point); return; }
            if (fingers.size === 2) {
                const other = [...fingers].find(([id]) => id !== e.pointerId)[1];
                const far = (a) => Math.hypot(a.x - other.x, a.y - other.y) || 1;
                zoom(far(point) / far(before), (point.x + other.x) / 2, (point.y + other.y) / 2);
            }
            look.x += (point.x - before.x) / fingers.size;
            look.y += (point.y - before.y) / fingers.size;
            fingers.set(e.pointerId, point);
            fitted = '';
            view.classList.add('moving');
            turn();
        }
        function released(e) {
            fingers.delete(e.pointerId);
            if (!fingers.size) listen(false);
            view.classList.remove('moving');
            if (!drag) return;
            const { id, near, ghost } = drag;
            letGo();
            if (e.type === 'pointerup' && ghost && near) move(id, near.place);
        }
        function dragged(point, e) {
            if (!drag.ghost) {
                if (Math.hypot(point.x - drag.from.x, point.y - drag.from.y) < 6) return;
                // The card itself stays where it is, and a picture of it goes along.
                drag.ghost = drag.el.cloneNode(true);
                drag.ghost.removeAttribute('data-step');
                drag.ghost.classList.add('workflow-ghost');
                document.body.append(drag.ghost);
                drag.el.classList.add('left');
                view.classList.add('dragging');
            }
            Object.assign(drag.ghost.style, { left: `${e.clientX - 40}px`, top: `${e.clientY - 24}px`, width: `${drag.el.offsetWidth}px`, height: '' });
            const inWorld = { x: (point.x - look.x) / look.zoom, y: (point.y - look.y) / look.zoom };
            let near = null;
            let least = NEAR;
            for (const p of places) {
                const far = Math.hypot(p.x - inWorld.x, p.y - inWorld.y);
                if (far < least && !drag.el.parentElement.contains(p.el)) [near, least] = [p, far];
            }
            if (near !== drag.near) {
                if (drag.near) drag.near.el.classList.remove('near');
                if (near) near.el.classList.add('near');
                drag.near = near;
            }
        }
        /** The picture was drawn again during a drag: the drag goes on with the new elements. */
        function again() {
            const { ghost, near } = drag;
            drag.el = world.querySelector(`[data-step="${CSS.escape(drag.id)}"]`);
            if (!drag.el || shown.locked) { drag.el = drag.el || world; letGo(); return; }
            if (ghost) drag.el.classList.add('left');
            drag.near = near && (places.find((p) => p.x === near.x && p.y === near.y) || null);
            if (drag.near) drag.near.el.classList.add('near');
        }
        function letGo() {
            if (!drag) return;
            if (drag.ghost) drag.ghost.remove();
            if (drag.near) drag.near.el.classList.remove('near');
            drag.el.classList.remove('left');
            view.classList.remove('dragging');
            dropped = !!drag.ghost;
            drag = null;
        }
        // The click that ends a drag isn't a choice. Only that one: the next press ends
        // it, and the keyboard's clicks (detail 0) always count. No timer: browsers hold
        // those back in a window that isn't in front.
        view.addEventListener('click', (e) => {
            if (dropped && e.detail) e.stopPropagation();
            dropped = false;
        }, { capture: true });

        // ---- The keyboard ----------------------------------------------------
        view.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && drag) { letGo(); return; }
            const card = e.target.closest('[data-step]');
            if (!card || e.ctrlKey || e.metaKey) return;
            const order = plan.cards.map((c) => c.step.id);
            const now = order.indexOf(card.dataset.step);
            const way = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
            const act = { Delete: 'delete', Backspace: 'delete', '+': 'add', Insert: 'add' }[e.key];
            if (way && e.altKey) command(way > 0 ? 'later' : 'earlier', card.dataset.step);
            else if (way) { const next = order[now + way]; if (next) { select(next); focus(next); } }
            else if (act) command(act, card.dataset.step);
            else return;
            e.preventDefault();
        });
        /** The keyboard goes to this card, and the card comes into the window. */
        function focus(id) {
            const el = world.querySelector(`[data-step="${CSS.escape(id)}"]`);
            if (!el) return;
            el.focus({ preventScroll: true });
            show(plan.cards.find((c) => c.step.id === id));
        }

        // ---- Drawing ---------------------------------------------------------
        function card({ step, frame, ...box }) {
            const state = (shown.states || {})[step.id];
            const wrong = (shown.wrong || {})[step.id];
            const chosen = shown.selected === step.id;
            const el = h('button', {
                type: 'button', 'data-step': step.id, 'data-kind': ICONS[step.kind] ? step.kind : 'other',
                class: ['workflow-card', frame && 'frame', chosen && 'chosen', wrong && 'wrong', state && `is-${state.state}`].filter(Boolean).join(' '),
                'aria-pressed': chosen, tabindex: chosen || (!shown.selected && step === plan.cards[0].step) ? 0 : -1,
                title: wrong || null, click: () => { select(step.id); }, dblclick: () => open(step.id),
            },
            h('span', { class: 'workflow-mark' }, icon(step.kind)),
            h('span', { class: 'workflow-words' }, h('strong', {}, step.title), h('span', {}, shown.about ? shown.about(step) : '')),
            wrong && h('span', { class: 'workflow-state', 'aria-label': wrong }, '!'),
            state && !wrong && h('span', { class: 'workflow-state', 'aria-label': `${SAYS[state.state]}${state.why ? `: ${state.why}` : ''}` }, { done: '✓', failed: '✕', stopped: '■' }[state.state] || ''),
            state && state.why && h('span', { class: 'workflow-why' }, state.why));
            at(el, frame ? { ...box, h: 46 } : box);
            return el;
        }

        /** One list of steps as a list of the page, with the lists inside it. */
        function outline(steps, name) {
            return h('ol', { class: 'workflow-steps', 'aria-label': name || null }, steps.map((step) => {
                const box = plan.cards.find((c) => c.step === step);
                const back = box.frame && h('span', { class: 'workflow-frame', 'data-kind': step.kind, 'aria-hidden': 'true' });
                if (back) at(back, box);
                return h('li', {}, back, card(box), WorkflowOutline.holds(step).map((key) => outline(step[key] || [], { otherwise: 'If not', steps: step.kind === 'if' ? 'If so' : 'For each entry' }[key])));
            }));
        }

        function end(kind, place, name) {
            const el = h(kind === 'start' ? 'button' : 'span', { class: `workflow-end ${shown.selected === kind ? 'chosen' : ''}`, 'data-kind': kind, ...(kind === 'start' ? { type: 'button', 'aria-label': name, title: name, click: start } : { 'aria-hidden': 'true' }) }, icon(kind));
            at(el, place);
            return el;
        }

        function draw(workflow, now = {}) {
            const had = document.activeElement && view.contains(document.activeElement) && document.activeElement.dataset.step;
            shown = now;
            plan = WorkflowOutline.layout(workflow);
            const svg = drawn('svg', { class: 'workflow-lines', width: plan.w, height: plan.h, 'aria-hidden': 'true' });
            places = [];
            const signs = [];
            for (const line of plan.lines) {
                svg.append(drawn('path', { d: WorkflowOutline.curve(line) }));
                if (!line.plain) svg.append(drawn('path', { class: 'tip', d: `M${line.x2 - 7} ${line.y2 - 5}l6 5l-6 5` }));
                const middle = WorkflowOutline.middle(line);
                if (line.word) {
                    const word = h('span', { class: 'workflow-word', 'aria-hidden': 'true' }, line.word === 'yes' ? 'Yes' : 'No');
                    at(word, { x: (line.x1 + line.x2 - line.after) / 2, y: (line.y1 + line.y2) / 2 });
                    signs.push(word);
                }
                if (line.place && !now.locked) {
                    const el = h('button', { type: 'button', class: 'workflow-add', tabindex: -1, 'aria-label': 'Add a step here', title: 'Add a step here', click: () => add(line.place, el) }, '+');
                    at(el, middle);
                    signs.push(el);
                    places.push({ place: line.place, ...middle, el });
                }
            }
            Object.assign(world.style, { width: `${plan.w}px`, height: `${plan.h}px` });
            world.replaceChildren(svg, end('start', plan.ends.start, 'Start: what the workflow asks for'), outline(workflow.steps), end('end', plan.ends.end), ...signs);
            view.classList.toggle('locked', !!now.locked);
            view.classList.toggle('ran', !!now.states);
            view.classList.toggle('running', Object.values(now.states || {}).some((s) => s.state === 'running'));
            if (had) { const el = world.querySelector(`[data-step="${CSS.escape(had)}"]`); if (el) el.focus({ preventScroll: true }); }
            if (drag) again();
            if (fitted) fit(fitted);
        }

        new ResizeObserver(() => { if (fitted) fit(fitted); }).observe(view);
        return { el: view, draw, fit: () => fit('all'), focus, zoom, onZoom: (fn) => { zoomed = fn; } };
    }

    const api = { icon, make };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.WorkflowCanvas = api;
}(typeof window === 'undefined' ? this : window));
