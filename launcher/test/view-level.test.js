'use strict';
// Simple and Advanced views (#300, part of #296).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { LEVELS, SIMPLE_SCREENS, normaliseLevel, isVisible, startTab, validLevel } = require('../view-level');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const { loadPage, mainSource, pageSource, offers, PAGE_SCRIPTS } = require('./page-source');
const allScreens = [...loadPage(PAGE_SCRIPTS.filter((f) => f !== 'page/start.js'))('SCREENS.map((s) => s.id)')];

test('the two levels, Simple first', () => {
    assert.deepStrictEqual(LEVELS, ['simple', 'advanced']);
});

test('Simple shows what a person needs on their own computer', () => {
    const simple = ['chat', 'connect', 'downloads', 'home', 'library', 'models', 'settings-all'];
    assert.deepStrictEqual([...SIMPLE_SCREENS].sort(), simple);
    assert.deepStrictEqual(allScreens.filter((t) => isVisible('simple', t)).sort(), simple);
});

test('every Simple screen exists in the menu', () => {
    for (const t of SIMPLE_SCREENS) assert.ok(allScreens.includes(t), t);
});

test('Advanced shows every screen', () => {
    assert.ok(allScreens.length >= 9, `found only ${allScreens.length} screens`);
    for (const t of allScreens) assert.strictEqual(isVisible('advanced', t), true, t);
});

test('Simple opens on AI Chat, Advanced on Home', () => {
    assert.strictEqual(startTab('simple'), 'chat');
    assert.strictEqual(startTab('advanced'), 'home');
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
    const main = mainSource();
    assert.match(main, /registerSafe\('view-level-get'/);
    assert.match(main, /registerSafe\('view-level-set'/);
    assert.match(main, /viewLevel/);
    assert.match(main, /ViewLevel\.validLevel\(/);
});

test('the preload exposes the two channels', () => {
    assert.ok(offers('viewLevelGet', 'view-level-get'));
    assert.ok(offers('viewLevelSet', 'view-level-set'));
});

test('the page applies the level at the start, and Settings changes it', () => {
    assert.ok(PAGE_SCRIPTS.indexOf('view-level.js') >= 0 && PAGE_SCRIPTS.indexOf('view-level.js') < PAGE_SCRIPTS.indexOf('page/shell.js'));
    assert.match(read('page/start.js'), /viewLevelGet/);
    assert.match(read('page/settings.js'), /choice\('Screens', \[\['simple', 'Simple'\], \['advanced', 'All'\]\], state\.viewLevel, async \(v\) => \{ await setViewLevel\(v\); \}\)/);
    assert.match(pageSource(), /ViewLevel\.isVisible\(/);
});

test('every script index.html loads is packaged', () => {
    const files = JSON.parse(read('package.json')).build.files;
    // The src of every <script> start tag; end tags are not matched.
    const scripts = [...read('index.html').matchAll(/<script\b[^>]*\bsrc="([^"]+)"/gi)].map((m) => m[1]);
    assert.ok(scripts.includes('view-level.js'));
    for (const s of scripts) assert.ok(files.includes(s) || files.includes(`${s.split('/')[0]}/**`), `${s} is not in build.files`);
});
