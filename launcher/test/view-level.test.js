'use strict';
// Simple and Advanced views (#300, part of #296).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { LEVELS, SIMPLE_TABS, normaliseLevel, isVisible, startTab, validLevel } = require('../view-level');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const allTabs = [...read('index.html').matchAll(/class="nav-item[^"]*" data-tab="([a-z-]+)"/g)].map((m) => m[1]);

test('the two levels, Simple first', () => {
    assert.deepStrictEqual(LEVELS, ['simple', 'advanced']);
});

test('Simple shows only AI Chat, Models, Connect apps, Settings and About', () => {
    assert.deepStrictEqual([...SIMPLE_TABS].sort(), ['about', 'chat', 'connect', 'models', 'settings']);
    assert.deepStrictEqual(allTabs.filter((t) => isVisible('simple', t)).sort(), ['about', 'chat', 'connect', 'models', 'settings']);
});

test('every Simple screen exists in the sidebar', () => {
    for (const t of SIMPLE_TABS) assert.ok(allTabs.includes(t), t);
});

test('Advanced shows every screen', () => {
    assert.ok(allTabs.length > 20, `parsed only ${allTabs.length} tabs`);
    for (const t of allTabs) assert.strictEqual(isVisible('advanced', t), true, t);
});

test('Simple opens on AI Chat, Advanced on the Dashboard', () => {
    assert.strictEqual(startTab('simple'), 'chat');
    assert.strictEqual(startTab('advanced'), 'dashboard');
});

test('anything that is not a level reads as Simple', () => {
    for (const v of [undefined, null, '', 'expert', 'ADVANCED', 1, {}, ['advanced']]) {
        assert.strictEqual(normaliseLevel(v), 'simple', JSON.stringify(v));
        assert.strictEqual(validLevel(v), false, JSON.stringify(v));
    }
    assert.strictEqual(normaliseLevel('advanced'), 'advanced');
    assert.strictEqual(validLevel('simple'), true);
    assert.strictEqual(validLevel('advanced'), true);
});

test('an unknown level shows only the Simple screens', () => {
    assert.strictEqual(isVisible('expert', 'deploy'), false);
    assert.strictEqual(isVisible('expert', 'chat'), true);
});

test('main.js stores the level in config.json and refuses other values', () => {
    const main = read('main.js');
    assert.match(main, /registerSafe\('view-level-get'/);
    assert.match(main, /registerSafe\('view-level-set'/);
    assert.match(main, /viewLevel/);
    assert.match(main, /ViewLevel\.validLevel\(/);
});

test('the preload exposes the two channels', () => {
    const preload = read('preload.js');
    assert.match(preload, /viewLevelGet: \(\) => ipcRenderer\.invoke\('view-level-get'\)/);
    assert.match(preload, /viewLevelSet: \(level\) => ipcRenderer\.invoke\('view-level-set', level\)/);
});

test('index.html loads view-level.js before page.js, and has the sidebar switch', () => {
    const html = read('index.html');
    const a = html.indexOf('<script src="view-level.js"></script>');
    const b = html.indexOf('<script src="page.js"></script>');
    assert.ok(a > 0 && a < b);
    assert.match(html, /id="view-level-toggle"[^>]*data-action="toggleViewLevel"/);
});

test('page.js applies the level and the switch is an allowed page action', () => {
    const page = read('page.js');
    assert.match(page, /function applyViewLevel\(/);
    assert.match(page, /window\.toggleViewLevel = toggleViewLevel/);
    assert.ok(read('page-actions.js').includes("'toggleViewLevel'"));
});

test('every script index.html loads is packaged', () => {
    const files = JSON.parse(read('package.json')).build.files;
    // The src of every <script> start tag; end tags are not matched.
    const scripts = [...read('index.html').matchAll(/<script\b[^>]*\bsrc="([^"]+)"/gi)].map((m) => m[1]);
    assert.ok(scripts.includes('view-level.js'));
    for (const s of scripts) assert.ok(files.includes(s), `${s} is not in build.files`);
});

test('the backend and deployment badges in the header are Advanced only', () => {
    const html = read('index.html');
    assert.match(html, /class="backend-indicator advanced-only" id="backend-indicator"/);
    assert.match(html, /class="deployment-mode-badge hub advanced-only" id="deployment-mode-badge"/);
    // page.js rewrites the badge's classes; it must keep advanced-only.
    assert.match(read('page.js'), /badge\.className = `deployment-mode-badge advanced-only \$\{mode\}`/);
});

test('Settings keeps the Coordinator and HUB cards for Advanced', () => {
    const page = read('page.js');
    for (const title of ['Enterprise Backend', 'Proxy URL', 'Tenant Type', 'Node Discovery', 'Hub Endpoints']) {
        assert.match(page, new RegExp(`class="card advanced-only"[^>]*>\\s*<h4[^>]*>${title}</h4>`), title);
    }
    assert.match(page, /id="settings-view-level"/);
});
