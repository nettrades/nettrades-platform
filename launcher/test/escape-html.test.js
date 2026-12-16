'use strict';
// Every value index.html renders into HTML must be escaped (security review
// H2). This test (1) checks escapeHtml/jsArg themselves, and (2) scans every
// HTML template literal in index.html and fails on any ${...} that is not
// escaped, numeric, a ternary of string literals / templates, a .map() that
// returns a template (checked in turn), or on the ALLOW list below with a
// reason. It also refuses '${...}' JS strings inside inline on*= handlers,
// where HTML escaping is undone before the JavaScript runs.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const HTML = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');

// ---- (1) the helpers ----------------------------------------------------
function extractFn(name) {
    const at = HTML.indexOf(`function ${name}(`);
    assert.ok(at >= 0, `${name} not found in index.html`);
    let depth = 0;
    for (let i = HTML.indexOf('{', at); i < HTML.length; i++) {
        if (HTML[i] === '{') depth++;
        if (HTML[i] === '}' && --depth === 0) return HTML.slice(at, i + 1);
    }
    throw new Error(`unterminated ${name}`);
}
const ctx = {};
vm.runInNewContext(`${extractFn('escapeHtml')}\n${extractFn('jsArg')}\nthis.escapeHtml = escapeHtml; this.jsArg = jsArg;`, ctx);

test('escapeHtml escapes all five HTML-special characters and keeps 0', () => {
    assert.strictEqual(ctx.escapeHtml(`<a href="x" onclick='y'>&</a>`),
        '&lt;a href=&quot;x&quot; onclick=&#39;y&#39;&gt;&amp;&lt;/a&gt;');
    assert.strictEqual(ctx.escapeHtml(0), '0');
    assert.strictEqual(ctx.escapeHtml(null), '');
    assert.strictEqual(ctx.escapeHtml(undefined), '');
});

test('jsArg gives a JS string literal that survives an HTML attribute', () => {
    const evil = `x');alert(1);//"<b>`;
    const attr = ctx.jsArg(evil);
    assert.ok(!/[<>"']/.test(attr), attr);
    // What the browser does: HTML-decode the attribute, then run it as JS.
    const decoded = attr.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<')
        .replace(/&gt;/g, '>').replace(/&amp;/g, '&');
    assert.strictEqual(vm.runInNewContext(decoded), evil);
});

// ---- (2) the scan ---------------------------------------------------------
// Reports every ${expr} inside a template literal whose text contains markup,
// including templates nested inside other templates' ${...}.
function scan(src, all = false) {
    const out = [];
    const lineOf = (pos) => src.slice(0, pos).split('\n').length;
    function skipString(k) {
        const q = src[k];
        k++;
        while (k < src.length && src[k] !== q) { if (src[k] === '\\') k++; k++; }
        return k + 1;
    }
    function template(start) { // index after the opening backtick
        let j = start;
        let text = '';
        const parts = [];
        while (j < src.length) {
            const c = src[j];
            if (c === '\\') { text += src.slice(j, j + 2); j += 2; continue; }
            if (c === '`') break;
            if (c === '$' && src[j + 1] === '{') {
                let depth = 1;
                let k = j + 2;
                while (k < src.length && depth > 0) {
                    const d = src[k];
                    if (d === '`') { k = template(k + 1); continue; }
                    if (d === '"' || d === "'") { k = skipString(k); continue; }
                    if (d === '{') depth++;
                    if (d === '}') depth--;
                    k++;
                }
                parts.push({ pos: j, expr: src.slice(j + 2, k - 1) });
                text += '\u0000';
                j = k;
                continue;
            }
            text += c;
            j++;
        }
        if (all || /<[a-zA-Z/!]/.test(text)) {
            for (const p of parts) out.push({ line: lineOf(p.pos), expr: p.expr.replace(/\s+/g, ' ').trim(), text });
        }
        return j + 1;
    }
    let k = 0;
    while (k < src.length) {
        const c = src[k];
        if (c === '/' && src[k + 1] === '/') { k = src.indexOf('\n', k); if (k < 0) break; continue; }
        if (c === '/' && src[k + 1] === '*') { k = src.indexOf('*/', k) + 2; continue; }
        if (c === '"' || c === "'") { k = skipString(k); continue; }
        if (c === '`') { k = template(k + 1); continue; }
        k++;
    }
    return out;
}

// Split on a top-level operator character (not inside (), [], {}, strings or templates).
function splitTop(expr, sep) {
    const parts = [];
    let depth = 0;
    let last = 0;
    for (let i = 0; i < expr.length; i++) {
        const c = expr[i];
        if (c === '"' || c === "'" || c === '`') {
            const q = c;
            i++;
            while (i < expr.length && expr[i] !== q) {
                if (expr[i] === '\\') i++;
                else if (q === '`' && expr[i] === '$' && expr[i + 1] === '{') {
                    let d = 1;
                    i += 2;
                    while (i < expr.length && d > 0) { if (expr[i] === '{') d++; if (expr[i] === '}') d--; i++; }
                    continue;
                }
                i++;
            }
            continue;
        }
        if ('([{'.includes(c)) depth++;
        if (')]}'.includes(c)) depth--;
        if (depth === 0 && expr.startsWith(sep, i)) {
            if (sep === '?' && (expr[i + 1] === '.' || expr[i + 1] === '?' || expr[i - 1] === '?')) continue;
            parts.push(expr.slice(last, i));
            last = i + sep.length;
            i += sep.length - 1;
        }
    }
    parts.push(expr.slice(last));
    return parts.map((s) => s.trim());
}

// Parse a top-level `cond ? a : b` (b may itself be a ternary). Returns
// [cond, a, b] or null.
function ternary(expr) {
    const q = splitTop(expr, '?');
    if (q.length < 2) return null;
    const cond = q[0];
    const rest = expr.slice(expr.indexOf(q[1], cond.length)).trim();
    // Find the ':' that matches this '?', skipping nested ?: pairs.
    let depth = 0;
    let nest = 0;
    for (let i = 0; i < rest.length; i++) {
        const c = rest[i];
        if (c === '"' || c === "'" || c === '`') {
            const qch = c;
            i++;
            while (i < rest.length && rest[i] !== qch) {
                if (rest[i] === '\\') i++;
                else if (qch === '`' && rest[i] === '$' && rest[i + 1] === '{') {
                    let d = 1;
                    i += 2;
                    while (i < rest.length && d > 0) { if (rest[i] === '{') d++; if (rest[i] === '}') d--; i++; }
                    continue;
                }
                i++;
            }
            continue;
        }
        if ('([{'.includes(c)) depth++;
        if (')]}'.includes(c)) depth--;
        if (depth !== 0) continue;
        if (c === '?' && rest[i + 1] !== '.' && rest[i + 1] !== '?' && rest[i - 1] !== '?') nest++;
        if (c === ':') {
            if (nest === 0) return [cond, rest.slice(0, i).trim(), rest.slice(i + 1).trim()];
            nest--;
        }
    }
    return null;
}

const STRING_LITERAL = /^(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")$/;
const NUMERIC = [
    /^[\w.?]+\.length$/,
    /\.toFixed\(\d*\)$/,
    /^Math\.(round|floor|ceil|max|min)\(/,
    /^Number\(/,
    /^format(Size|Vram)\(/,
    /^\(?[\w.?]+ \/ \d+(?: \/ \d+)*\)?\.toFixed\(\d*\)$/,
];

// Expressions that are safe but match none of the rules above. Each one
// says why. Keep this list short: prefer escapeHtml() at the call site.
const ALLOW = {
    // Pre-built HTML, assembled from templates that this test checks too.
    cards: 'HTML built from checked templates',
    spokeCards: 'HTML built from checked templates',
    utilHtml: 'HTML built from checked templates',
    rpcList: 'HTML built from checked templates (escapeHtml per item)',
    gpuHtml: 'HTML built from checked templates',
    gpuSummary: 'HTML built from checked templates',
    badge: 'HTML built from checked templates',
    meta: 'HTML built from checked templates',
    warmSpare: 'HTML built from checked templates',
    rows: 'token table rows: HTML built from checked templates',
    "n.rpc_backends.map(b => escapeHtml(b)).join('<br>')": 'each item escaped',
    // Values chosen by the page itself from fixed tables.
    statusClass: 'set from a fixed table of CSS class names',
    statusLabel: 'set from a fixed table of labels',
    stateLabel: "one of 'active' | 'expired' | 'revoked', set by the page",
    trackColor: 'looked up in a fixed colour table',
    'info.color': 'fixed per-vendor colour table',
    'info.icon': 'fixed per-vendor icon table',
    'colors[track] || \'#fff\'': 'fixed colour table; unknown tracks get #fff',
    "icons[track] || '→'": 'fixed icon table',
    's.icon': 'dashboard stat cards defined in the page',
    's.label': 'dashboard stat cards defined in the page',
    'state.version': 'app.getVersion() from main, not network data',
    'state.selectedClusterId || 1': 'number set by the page',
    "roleLabels[p.recommended_role] || escapeHtml(p.recommended_role)": 'fixed table, fallback escaped',
};

function isSafe(expr) {
    if (expr in ALLOW) return true;
    if (/^(escapeHtml|jsArg|escapeForInlineHandler)\(/.test(expr) && expr.endsWith(')')) return true;
    if (STRING_LITERAL.test(expr)) return true;
    // A template literal: its own ${...} are scanned separately, but only
    // when it contains markup, so a markup-free template must be all literal.
    if (expr.startsWith('`') && expr.endsWith('`')) {
        if (/<[a-zA-Z/!]/.test(expr)) return true;
        return scan(expr, true).every((p) => isSafe(p.expr));
    }
    if (/^-?\d+(\.\d+)?$/.test(expr)) return true;
    if (NUMERIC.some((re) => re.test(expr))) return true;
    // A .map(...) that returns templates (each checked) or escaped values, then .join(...).
    if (/\.map\(/.test(expr) && /\.join\([^)]*\)$/.test(expr) && /=>\s*(\{[\s\S]*return\s*)?`\s*</.test(expr)) return true;
    if (/^[\w.?]+\.map\(escapeHtml\)\.join\([^)]*\)$/.test(expr)) return true;
    // A .map() whose callback returns a markup-free template: check what goes in it.
    if (/\.map\(/.test(expr) && /\.join\([^)]*\)$/.test(expr) && /=>\s*`/.test(expr)) {
        return scan(expr, true).every((p) => isSafe(p.expr));
    }
    // cond ? a : b — the condition is never rendered; both branches must be safe.
    const t = ternary(expr);
    if (t) return isSafe(t[1]) && isSafe(t[2]);
    // a || b, a && b: every operand that can be rendered must be safe.
    for (const op of ['||', '??']) {
        const ops = splitTop(expr, op);
        if (ops.length > 1) return ops.every(isSafe);
    }
    const plus = splitTop(expr, '+');
    if (plus.length > 1) return plus.every(isSafe);
    const and = splitTop(expr, '&&');
    if (and.length > 1) return isSafe(and[and.length - 1]);
    if (/^\(.*\)$/.test(expr)) return isSafe(expr.slice(1, -1).trim());
    return false;
}

test('every value rendered into HTML in index.html is escaped', () => {
    const sites = scan(HTML);
    assert.ok(sites.length > 150, `scanner found only ${sites.length} sites`);
    const bad = sites.filter((s) => !isSafe(s.expr)).map((s) => `index.html:${s.line}  \${${s.expr.slice(0, 120)}}`);
    assert.deepStrictEqual(bad, []);
});

// Index just past the string or template literal that starts at i.
function skipLiteral(src, i) {
    const q = src[i];
    let k = i + 1;
    while (k < src.length && src[k] !== q) {
        if (src[k] === '\\') { k += 2; continue; }
        if (q === '`' && src[k] === '$' && src[k + 1] === '{') {
            let d = 1;
            k += 2;
            while (k < src.length && d > 0) {
                if (src[k] === '`' || src[k] === '"' || src[k] === "'") { k = skipLiteral(src, k); continue; }
                if (src[k] === '{') d++;
                if (src[k] === '}') d--;
                k++;
            }
            continue;
        }
        k++;
    }
    return k + 1;
}

// The source of the statement starting at i, up to its top-level ';' (or
// the bracket that closes the enclosing expression).
function statementAt(src, i) {
    let depth = 0;
    for (let j = i; j < src.length; j++) {
        const c = src[j];
        if (c === '"' || c === "'" || c === '`') { j = skipLiteral(src, j) - 1; continue; }
        if ('([{'.includes(c)) depth++;
        if (')]}'.includes(c) && --depth < 0) return src.slice(i, j);
        if (depth === 0 && c === ';') return src.slice(i, j + 1);
    }
    return src.slice(i);
}

// Allowlisted HTML variables: everything that goes into the templates they
// are built from must be safe too, markup or not.
test('allowlisted HTML variables are built only from safe values', () => {
    const bad = [];
    for (const name of Object.keys(ALLOW).filter((k) => /^\w+$/.test(k))) {
        const re = new RegExp(`(?:const|let|var)\\s+${name}\\s*=|(?<![\\w.])${name}\\s*\\+?=(?!=)`, 'g');
        for (const m of HTML.matchAll(re)) {
            const stmt = statementAt(HTML, m.index);
            for (const p of scan(stmt, true)) {
                if (!isSafe(p.expr)) bad.push(`${name}: \${${p.expr.slice(0, 100)}}`);
            }
        }
    }
    assert.deepStrictEqual(bad, []);
});

test("no inline on*= handler builds a JS string with '${...}'", () => {
    const bad = [];
    HTML.split('\n').forEach((line, i) => {
        if (/\son[a-z]+="[^"]*'\$\{/.test(line) || /\son[a-z]+='[^']*\$\{/.test(line)) bad.push(`index.html:${i + 1}`);
    });
    assert.deepStrictEqual(bad, [], "use onclick=\"fn(${jsArg(value)})\" instead of '${value}'");
});

test('the scanner itself finds a planted unescaped value', () => {
    const planted = scan('el.innerHTML = `<td>${row.name}</td><td>${escapeHtml(row.ok)}</td>`;');
    assert.deepStrictEqual(planted.filter((s) => !isSafe(s.expr)).map((s) => s.expr), ['row.name']);
});
