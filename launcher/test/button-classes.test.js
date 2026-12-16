'use strict';
// Every button style in index.html (.btn-primary, .btn-secondary, ...) only
// sets colours; padding, radius and border come from the base .btn class.
// A button with a variant but no "btn" renders as a raw grey browser button.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const VARIANT = /^btn-(primary|secondary|success|danger|warning|outline)$/;

// class="..." / class='...' attributes and className = '...' assignments,
// including both branches of a ternary.
function classLists(src) {
    const out = [];
    const re = /class=(["'])([^"'$]*)\1|\.className\s*=\s*([^;\n]+)/g;
    let m;
    while ((m = re.exec(src))) {
        if (m[2] !== undefined) { out.push(m[2]); continue; }
        for (const s of m[3].matchAll(/(["'])([^"']*)\1/g)) out.push(s[2]);
    }
    return out;
}

test('the scan finds the page\'s buttons', () => {
    assert.ok(classLists(html).filter((c) => c.split(/\s+/).some((t) => VARIANT.test(t))).length > 50);
});

test('every btn-<variant> class list also has the base btn class', () => {
    const bad = classLists(html).filter((c) => {
        const t = c.split(/\s+/);
        return t.some((x) => VARIANT.test(x)) && !t.includes('btn');
    });
    assert.deepStrictEqual(bad, []);
});

test('the scan catches a missing btn, including in a ternary', () => {
    const sample = `<button class="btn-primary">x</button> b.className = ok ? 'btn btn-secondary' : 'btn-danger';`;
    const bad = classLists(sample).filter((c) => c.split(/\s+/).some((x) => VARIANT.test(x)) && !c.split(/\s+/).includes('btn'));
    assert.deepStrictEqual(bad, ['btn-primary', 'btn-danger']);
});
