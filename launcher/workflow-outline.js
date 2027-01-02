// =============================================================================
// FILE: launcher/workflow-outline.js
// PURPOSE:
//   What the workflow editor (workflows-admin.js, #977) does with a workflow
//   itself, without a page: find, add, move, copy and delete steps, say which
//   values a step can use, undo, and where each card of the picture goes.
//
//   A workflow is an OUTLINE: a list of steps, and steps that hold lists of steps
//   (src/core/workflow_format.py). So the lines of the picture follow from the
//   order, and nobody can leave one loose.
//
//   Nothing here changes what it is given: each change returns a new workflow.
//   That makes undo a list of the earlier ones (History).
//
//   A PLACE, where a step can go, is { parent, key, at }: the step that holds the
//   list (null for the outermost one), which of its lists, and the position.
//
//   A step of a kind that this page doesn't know is kept and drawn like the
//   others: a newer Coordinator may have sent it.
//
//   Tested in test/workflow-outline.test.js. The image of the web pages holds a
//   copy of this file.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* exported WorkflowOutline */

(function (root) {
    'use strict';

    const REFERENCE = /\{\{\s*([^{}]{1,200}?)\s*\}\}/g;
    const HOLDS = { if: ['steps', 'otherwise'], for_each: ['steps'] };

    /** The lists of steps that a step holds. */
    function holds(step) {
        return HOLDS[step.kind] || Object.keys(step).filter((k) => Array.isArray(step[k]) && step[k].length && step[k].every((s) => s && s.id && s.kind));
    }

    /** Every step in the order in which it is read, with where it is: fn(step, place, parents). */
    function walk(steps, fn, parent = null, key = 'steps', parents = []) {
        steps.forEach((step, at) => {
            fn(step, { parent, key, at }, parents);
            for (const inside of holds(step)) walk(step[inside] || [], fn, step.id, inside, [...parents, step]);
        });
    }

    function find(workflow, id) {
        let found = null;
        walk(workflow.steps, (step, place, parents) => { if (step.id === id) found = { step, place, parents }; });
        return found;
    }

    const copyOf = (value) => JSON.parse(JSON.stringify(value));

    /** The list that a place is in, in a workflow that may be changed. */
    function listOf(workflow, { parent, key }) {
        if (parent === null) return workflow.steps;
        const { step } = find(workflow, parent);
        step[key] = step[key] || [];
        return step[key];
    }

    const ids = (workflow) => {
        const all = new Set(['input', 'item']);
        walk(workflow.steps, (s) => all.add(s.id));
        return all;
    };

    /** An id that isn't taken: "answer", "answer_2", ... */
    function freeId(taken, base) {
        const plain = base.replace(/_\d+$/, '').slice(0, 34);
        let id = plain;
        for (let n = 2; taken.has(id); n += 1) id = `${plain}_${n}`;
        return id;
    }

    function add(workflow, place, step) {
        const next = copyOf(workflow);
        listOf(next, place).splice(place.at, 0, copyOf(step));
        return next;
    }

    function remove(workflow, id) {
        const next = copyOf(workflow);
        const { place } = find(next, id);
        listOf(next, place).splice(place.at, 1);
        return next;
    }

    /** Another step in the place of this one, with the same id. */
    function change(workflow, step) {
        const next = copyOf(workflow);
        const { place } = find(next, step.id);
        listOf(next, place)[place.at] = copyOf(step);
        return next;
    }

    /** The step goes to another place. The same workflow when it can't: not into itself. */
    function move(workflow, id, to) {
        const { step, place } = find(workflow, id);
        const same = place.parent === to.parent && place.key === to.key;
        if (same && (to.at === place.at || to.at === place.at + 1)) return workflow;
        if (to.parent !== null) {
            const into = find(workflow, to.parent);
            if (to.parent === id || into.parents.some((p) => p.id === id)) return workflow;
        }
        return add(remove(workflow, id), { ...to, at: same && to.at > place.at ? to.at - 1 : to.at }, step);
    }

    /** All references in a text, or in anything that holds texts, with another first word. */
    function renamed(value, names) {
        if (typeof value === 'string') {
            return value.replace(REFERENCE, (all, path) => {
                const [first, ...rest] = path.split('.');
                return names.has(first) ? `{{${[names.get(first), ...rest].join('.')}}}` : all;
            });
        }
        if (Array.isArray(value)) return value.map((v) => renamed(v, names));
        if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, renamed(v, names)]));
        return value;
    }

    /** A copy with ids of its own. What its steps say about each other goes along. */
    function twin(workflow, step) {
        const taken = ids(workflow);
        const names = new Map();
        walk([step], (s) => {
            const id = freeId(taken, s.id);
            taken.add(id);
            names.set(s.id, id);
        });
        const made = renamed(copyOf(step), names);
        walk([made], (s) => { s.id = names.get(s.id); });
        return made;
    }

    /** What is given to the steps after this one, to choose from: [{ path, name, list }]. */
    function parts(step) {
        const fields = Object.keys((step.gives && step.gives.fields) || {});
        const list = step.kind === 'system' || step.kind === 'documents' || step.kind === 'for_each' || (step.gives && step.gives.list);
        const found = [{ path: step.id, name: step.title, list: Boolean(list) }];
        if (list) found.push({ path: `${step.id}.count`, name: `${step.title}: how many` });
        else found.push(...fields.map((f) => ({ path: `${step.id}.${f}`, name: `${step.title}: ${f}` })));
        return found;
    }

    /** The values that a step can use: what the person fills in, what the steps
     *  before it gave, and the entry of the loops around it. fieldsOf(step) names
     *  the fields of the entries that a system or the documents give. */
    function values(workflow, id, fieldsOf = () => []) {
        const found = (workflow.asks || []).map((a) => ({ path: `input.${a.name}`, name: a.label || a.name }));
        const at = find(workflow, id);
        const way = [...at.parents, at.step];
        let list = workflow.steps;
        way.forEach((here, depth) => {
            for (const before of list) {
                if (before.id === here.id) break;
                found.push(...parts(before));
            }
            const next = way[depth + 1];
            if (next) list = holds(here).map((k) => here[k] || []).find((l) => l.some((s) => s.id === next.id));
        });
        const loop = at.parents.filter((p) => p.kind === 'for_each').at(-1);
        if (loop) {
            found.push({ path: 'item', name: 'This entry' });
            const source = find(workflow, [...(loop.list || '').matchAll(REFERENCE)].map((m) => m[1])[0]);
            const fields = source ? [...Object.keys((source.step.gives && source.step.gives.fields) || {}), ...fieldsOf(source.step)] : [];
            found.push(...fields.map((f) => ({ path: `item.${f}`, name: `This entry: ${f}` })));
        }
        return found;
    }

    /** A text with the names of its references instead of what stands for them. */
    function readable(workflow, text) {
        return String(text || '').replace(REFERENCE, (_, path) => {
            const [first, ...rest] = path.split('.');
            const more = rest.map((w) => (w === 'count' ? 'how many' : /^\d+$/.test(w) ? `no. ${Number(w) + 1}` : w));
            if (first === 'input') {
                const asked = (workflow.asks || []).find((a) => a.name === rest[0]);
                return `‹${asked ? asked.label : rest.join(' ')}›`;
            }
            const step = first === 'item' ? { title: 'this entry' } : (find(workflow, first) || { step: { title: first } }).step;
            return `‹${[step.title, ...more].join(': ')}›`;
        });
    }

    // -------------------------------------------------------------------------
    // Where everything goes. The steps of one list stand on one line from left to
    // right; the two ways of an "if" lie above and below it, and "for each" is a
    // frame around its steps.
    // -------------------------------------------------------------------------
    const CARD = { w: 232, h: 72 };
    const GAP = 68; // between two cards: room for the line and its +
    const FORK = 124; // from an "if" to its ways, and back together
    const LEVEL = 50; // how much of that is level, with room for a +
    const APART = 40; // between the two ways
    const FRAME = { head: 46, pad: 22, lead: 56 }; // lead: from the edge of a frame to its first card
    const EMPTY = 96; // a list without a step, which has room for a +

    /** How much room a list needs: { w, up, down }, above and below its line. */
    function roomOfList(steps) {
        if (!steps.length) return { w: EMPTY, up: 22, down: 22 };
        const rooms = steps.map(roomOf);
        return {
            w: rooms.reduce((sum, r) => sum + r.w, 0) + GAP * (steps.length - 1),
            up: Math.max(...rooms.map((r) => r.up)), down: Math.max(...rooms.map((r) => r.down)),
        };
    }
    function roomOf(step) {
        const inside = holds(step);
        if (step.kind === 'if') {
            const [yes, no] = inside.map((k) => roomOfList(step[k] || []));
            return { w: CARD.w + FORK * 2 + Math.max(yes.w, no.w), up: Math.max(CARD.h / 2, yes.up + yes.down + APART / 2), down: Math.max(CARD.h / 2, no.up + no.down + APART / 2) };
        }
        if (!inside.length) return { w: CARD.w, up: CARD.h / 2, down: CARD.h / 2 };
        const list = roomOfList(step[inside[0]] || []);
        return { w: Math.max(CARD.w, list.w + FRAME.lead * 2), up: list.up + FRAME.pad + FRAME.head, down: list.down + FRAME.pad };
    }

    /** { cards: [{ step, place, x, y, w, h, frame }], lines: [{ x1, y1, x2, y2, place, word }],
     *    ends: { start: { x, y }, end: { x, y } }, w, h } */
    function layout(workflow) {
        const cards = [];
        const lines = [];
        const room = roomOfList(workflow.steps);
        const top = Math.max(room.up, CARD.h / 2);

        /** One list, from x on the line y. Returns where its last card ends. */
        function list(steps, parent, key, x, y) {
            let from = x;
            steps.forEach((step, at) => {
                if (at) lines.push({ x1: from, y1: y, x2: from + GAP, y2: y, place: { parent, key, at } });
                from = one(step, { parent, key, at }, at ? from + GAP : from, y);
            });
            return from;
        }
        function one(step, place, x, y) {
            const inside = holds(step);
            const size = roomOf(step);
            if (step.kind === 'if') {
                cards.push({ step, place, x, y: y - CARD.h / 2, w: CARD.w, h: CARD.h });
                const out = x + CARD.w;
                const meet = x + size.w;
                const ways = inside.map((k) => roomOfList(step[k] || []));
                const at = [y - APART / 2 - ways[0].down, y + APART / 2 + ways[1].up];
                inside.forEach((k, n) => {
                    const steps = step[k] || [];
                    const word = n ? 'no' : 'yes';
                    lines.push({ x1: out, y1: y, x2: out + FORK, y2: at[n], word, after: LEVEL, place: steps.length ? { parent: step.id, key: k, at: 0 } : null });
                    const end = steps.length ? list(steps, step.id, k, out + FORK, at[n]) : out + FORK;
                    if (end < meet - FORK) lines.push({ x1: end, y1: at[n], x2: meet - FORK, y2: at[n], plain: true, place: steps.length ? null : { parent: step.id, key: k, at: 0 } });
                    lines.push({ x1: meet - FORK, y1: at[n], x2: meet, y2: y, plain: true, before: LEVEL, place: steps.length ? { parent: step.id, key: k, at: steps.length } : null });
                });
                return meet;
            }
            if (!inside.length) {
                cards.push({ step, place, x, y: y - CARD.h / 2, w: CARD.w, h: CARD.h });
                return x + CARD.w;
            }
            // A frame, with its list on the same line as what is around it.
            const [k] = inside;
            const steps = step[k] || [];
            cards.push({ step, place, x, y: y - size.up, w: size.w, h: size.up + size.down, frame: true });
            const end = steps.length ? list(steps, step.id, k, x + FRAME.lead, y) : x + FRAME.lead;
            lines.push({ x1: x, y1: y, x2: steps.length ? x + FRAME.lead : x + size.w, y2: y, plain: !steps.length, place: { parent: step.id, key: k, at: 0 } });
            if (steps.length) lines.push({ x1: end, y1: y, x2: x + size.w, y2: y, plain: true, place: { parent: step.id, key: k, at: steps.length } });
            return x + size.w;
        }

        const DOT = 52; // the round marks at both ends
        const first = DOT + GAP;
        const n = workflow.steps.length;
        lines.push({ x1: DOT, y1: top, x2: n ? first : first + EMPTY, y2: top, place: { parent: null, key: 'steps', at: 0 } });
        const last = n ? list(workflow.steps, null, 'steps', first, top) : first + EMPTY - GAP;
        if (n) lines.push({ x1: last, y1: top, x2: last + GAP, y2: top, place: { parent: null, key: 'steps', at: n } });
        const end = last + GAP;
        return { cards, lines, ends: { start: { x: 0, y: top - DOT / 2 }, end: { x: end, y: top - DOT / 2 } }, w: end + DOT, h: top + Math.max(room.down, CARD.h / 2) };
    }

    /** The line from one place to another: straight, or a curve that begins and
     *  ends level. before, after: how much of it is straight at its two ends. */
    function curve({ x1, y1, x2, y2, before = 0, after = 0 }) {
        if (y1 === y2) return `M${x1} ${y1}H${x2}`;
        const [from, to] = [x1 + before, x2 - after];
        const half = (to - from) / 2;
        return `M${x1} ${y1}H${from}C${from + half} ${y1} ${to - half} ${y2} ${to} ${y2}H${x2}`;
    }

    /** Where the + of a line goes: in the middle of it, or of its level part. */
    function middle({ x1, y1, x2, y2, before, after, plain }) {
        if (before) return { x: x1 + before / 2, y: y1 };
        if (after) return { x: x2 - after / 2 - 6, y: y2 };
        return { x: (x1 + x2) / 2 - (plain ? 0 : 2), y: (y1 + y2) / 2 };
    }

    /** What was there before, to undo and redo. */
    class History {
        constructor(now, most = 100) {
            this.now = now;
            this.most = most;
            this.before = [];
            this.after = [];
            this.last = '';
        }

        /** what: changes of the same field one after the other are one step back. */
        put(next, what = '') {
            if (next === this.now) return;
            if (!what || what !== this.last) this.before = [...this.before, this.now].slice(-this.most);
            this.last = what;
            this.now = next;
            this.after = [];
        }

        undo() {
            if (this.before.length) { this.after.push(this.now); this.now = this.before.pop(); this.last = ''; }
            return this.now;
        }

        redo() {
            if (this.after.length) { this.before.push(this.now); this.now = this.after.pop(); this.last = ''; }
            return this.now;
        }
    }

    const api = { CARD, History, add, change, curve, find, freeId, holds, ids, layout, middle, move, readable, remove, twin, values, walk };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.WorkflowOutline = api;
}(typeof window === 'undefined' ? this : window));
