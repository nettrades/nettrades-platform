// =============================================================================
// FILE: launcher/test/page.test.js
// PURPOSE:
//   The Launcher's page as a whole: nothing is ever set as HTML, every request
//   to the main process exists, every entry of the menu has a screen, and
//   every style and file is there. And the small functions that decide what a
//   person reads.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { ROOT, read, loadPage, pageSource, MAIN_FILES, PAGE_FILES, PAGE_SCRIPTS } = require('./page-source');

const html = read('index.html');
const styles = [...html.matchAll(/<link rel="stylesheet" href="([^"]+)"/g)].map((m) => m[1]);
const page = loadPage(PAGE_SCRIPTS.filter((f) => f !== 'page/start.js'));
const plain = (value) => JSON.parse(JSON.stringify(value));

// ─── What the page may do ────────────────────────────────────────────────────

test('nothing is set as HTML, in no file, and the browser would refuse it', () => {
    const ways = /\b(innerHTML|outerHTML)\s*\+?=|\b(insertAdjacentHTML|createContextualFragment|DOMParser|setHTMLUnsafe|srcdoc)\b|document\.write/;
    const found = PAGE_SCRIPTS.flatMap((f) => read(f).split('\n').map((line, i) => [`${f}:${i + 1}`, line.replace(/\/\/.*$/, '')])).filter(([, line]) => ways.test(line)).map(([where]) => where);
    assert.deepStrictEqual(found, []);
    assert.match(html, /require-trusted-types-for 'script'/);
});

test('the page has no script, style or handler of its own, only files', () => {
    const body = html.replace(/<!--[\s\S]*?-->/g, '');
    assert.strictEqual([...body.matchAll(/<script\b([^>]*)>/gi)].filter((m) => !/^ src="[a-z/-]+\.js"$/.test(m[1])).length, 0);
    assert.doesNotMatch(body, /<style\b|\sstyle=|\son[a-z]+\s*=/i);
    assert.doesNotMatch(body, /https?:|\/\//);
});

test('no element gets a style or a handler as an attribute: the page\'s policy would drop it', () => {
    for (const f of PAGE_SCRIPTS) assert.doesNotMatch(read(f).replace(/\/\/.*$/gm, ''), /setAttribute\(\s*'(style|on)|\bstyle: (?!'percent')['`]/, f);
});

test('the page asks before something that can\'t be taken back with its own dialog, never with one of the browser', () => {
    for (const f of PAGE_SCRIPTS) assert.doesNotMatch(read(f).replace(/\/\/.*$/gm, ''), /(^|[^.\w])(confirm|alert|prompt)\(|window\.(confirm|alert|prompt)\b/, f);
});

// ─── Everything is there ─────────────────────────────────────────────────────

test('every entry of the menu and every tab has a screen, and every screen an entry', () => {
    const places = plain(page('PLACES.map((p) => p.id)'));
    assert.ok(places.length >= 25, `${places.length} places`);
    assert.strictEqual(new Set(places).size, places.length, 'a name is there twice');
    assert.deepStrictEqual(places.filter((id) => page(`typeof views[${JSON.stringify(id)}]`) !== 'function'), []);
    assert.deepStrictEqual(plain(page('Object.keys(views)')).filter((id) => !places.includes(id)), []);
});

test('every link to a screen leads to one', () => {
    const places = plain(page('PLACES.map((p) => p.id)'));
    const links = [...pageSource().matchAll(/switchTab\('([^']+)'\)/g)].map((m) => m[1]);
    assert.ok(links.length > 15, `${links.length} links`);
    assert.deepStrictEqual(links.filter((id) => !places.includes(id)), []);
});

test('the files of the page are there and in the package, and no other one waits for nobody', () => {
    const { files } = JSON.parse(read('package.json')).build;
    const packed = (f) => files.includes(f) || files.includes(`${f.split('/')[0]}/**`);
    const all = [...MAIN_FILES, ...PAGE_FILES, ...styles, 'preload.js', 'mark.svg'];
    assert.deepStrictEqual(all.filter((f) => !fs.existsSync(path.join(ROOT, f)) || !packed(f)), []);
    const inFolder = (folder, end) => fs.readdirSync(path.join(ROOT, folder)).filter((f) => f.endsWith(end)).map((f) => `${folder}/${f}`);
    assert.deepStrictEqual(inFolder('page', '.js').filter((f) => !PAGE_SCRIPTS.includes(f)), []);
    assert.deepStrictEqual(inFolder('styles', '.css').filter((f) => !styles.includes(f)), []);
});

test('no file of the Launcher is so long that it is hard to work with', () => {
    // markdown.js, model-rule.js, models-view.js and node-daemon.js are the
    // longest. A longer file wants to be two.
    const files = [...MAIN_FILES, ...PAGE_FILES, 'preload.js', ...fs.readdirSync(ROOT).filter((f) => f.endsWith('.js'))];
    const long = [...new Set(files)].map((f) => [f, read(f).split('\n').length]).filter(([, lines]) => lines > 650);
    assert.deepStrictEqual(long, []);
});

test('colours come from the names in styles/base.css, so both themes have them', () => {
    // A grey or white veil works on both; the three modes have colours of their own.
    const found = styles.filter((f) => f !== 'styles/base.css').flatMap((f) => read(f).replace(/\/\*[\s\S]*?\*\//g, '').split('\n').map((line) => [f, line]))
        .filter(([, line]) => /#[0-9a-f]{3,8}\b|rgba?\(/i.test(line.replace(/var\([^)]*\)/g, '').replace(/rgba\((\d+), \1, \1, [\d.]+\)|--mode: #\w+|rgba\(5, 8, 15, 0\.6\)/g, '')))
        .map(([f, line]) => `${f}: ${line.trim()}`);
    assert.deepStrictEqual(found, []);
});

test('both themes give every name a colour, and each name that is used exists', () => {
    const base = read('styles/base.css');
    const block = (start) => { const at = base.indexOf(start); return [...base.slice(at, base.indexOf('\n}', at)).matchAll(/(--[a-z-]+):/g)].map((m) => m[1]); };
    const dark = block(':root {');
    assert.deepStrictEqual(block('html[data-theme="light"] {').filter((n) => !dark.includes(n)), []);
    assert.deepStrictEqual(dark.filter((n) => !['--radius', '--radius-small', '--side'].includes(n) && !block('html[data-theme="light"] {').includes(n)), []);
    const used = styles.flatMap((f) => [...read(f).matchAll(/var\((--[a-z-]+)\)/g)].map((m) => m[1]).filter((n) => !read(f).includes(`${n}: `)).map((n) => `${f} ${n}`));
    assert.deepStrictEqual(used.filter((u) => !dark.includes(u.split(' ')[1])), []);
});

// ─── What a person reads ─────────────────────────────────────────────────────

test('a version: a release gets a v, a build from the source stays as it is', () => {
    const label = page('versionLabel');
    for (const [given, shown] of [['1.0.0', 'v1.0.0'], ['0.4.1-rc.2', 'v0.4.1-rc.2'], ['2.0', 'v2.0'], ['f2d74f2', 'f2d74f2'], ['327adbe', '327adbe'], ['1234567', '1234567'], ['dev', 'dev'], ['v1.2.0', 'v1.2.0'], ['', '?'], [undefined, '?'], [null, '?']]) {
        assert.strictEqual(label(given), shown);
    }
    assert.doesNotMatch(pageSource().replace(/const versionLabel.*/, ''), /`v\$\{/, 'something writes the v by hand');
});

test('Home says how things are, the most urgent first', () => {
    assert.ok(pageSource().includes('node.data.card_not_used'), 'a graphics card that isn\'t used is said (#934)');
    const home = (...args) => { const s = page('homeState')(...args); return [s.kind, s.title, s.does]; };
    const up = { success: true, data: { engine_check: { done: true, ok: true } } };
    const one = { models: [{ id: 'a.gguf', name: 'Model A' }], loaded: '', starting: '' };
    assert.deepStrictEqual(home(null, { models: null }, null), ['', 'One moment…', undefined]);
    assert.deepStrictEqual(home({ success: false, error: 'x' }, one, null), ['bad', 'Your AI is not running', 'again']);
    assert.strictEqual(home({ success: true, data: { engine_check: { done: true, ok: false, error: 'no' } } }, one, null)[1], 'This computer can’t run a model yet');
    assert.deepStrictEqual(home(up, one, null), ['good', 'Your AI is ready', 'chat']);
    const hot = { success: true, data: { ...up.data, too_hot: { degrees: 87, limit: 85 } } };
    assert.deepStrictEqual(home(hot, one, null), ['warn', 'The graphics card is too hot', undefined]);
    assert.deepStrictEqual(home(up, { ...one, starting: 'a.gguf' }, null), ['warn', 'Starting Model A…', 'chat']);
    assert.match(page('homeState')(up, { ...one, loaded: 'a.gguf' }, null).text, /^Model A is loaded/);
    assert.deepStrictEqual(home(up, { models: [] }, { name: 'Model B', percent: 5 }), ['warn', 'Model B is on its way', 'downloads']);
    assert.deepStrictEqual(home(up, { models: [] }, null), ['warn', 'Choose your first model', 'welcome']);
    assert.deepStrictEqual(home({ success: true, data: { ...up.data, paused_until: 'resumed' } }, one, null), ['warn', 'Paused until you continue', 'goOn']);
    assert.deepStrictEqual(home({ success: true, data: { ...up.data, paused_until: '' } }, one, null), ['good', 'Your AI is ready', 'chat']);
});

test('Find leads to what a person calls it, also by an old name', () => {
    const first = (words) => page('findPlaces')(words)[0]?.id;
    for (const [words, id] of [['back', 'backup'], ['gpu', 'nodes'], ['docker', 'containers'], ['dark', 'settings'], ['api key', 'connect'], ['wireguard', 'vpn'], ['install', 'deploy'], ['restore', 'backup'], ['failover', 'routing'], ['update', 'updates']]) {
        assert.strictEqual(first(words), id, words);
    }
    assert.deepStrictEqual(plain(page('findPlaces')('zzz')), []);
    assert.strictEqual(page('findPlaces')('').length, page('PLACES.length'));
});

test('a service: what does not work comes first', () => {
    const is = (state, health = '', code = 0) => [...page('serviceState')({ state, health, code })];
    assert.deepStrictEqual(is('running', 'healthy'), ['Running', 'good', 3]);
    assert.deepStrictEqual(is('running'), ['Running', 'good', 3]);
    assert.deepStrictEqual(is('running', 'unhealthy'), ['Does not answer', 'bad', 0]);
    assert.deepStrictEqual(is('running', 'starting'), ['Starting', 'warn', 1]);
    assert.deepStrictEqual(is('restarting'), ['Fails and starts again', 'bad', 0]);
    assert.deepStrictEqual(is('exited'), ['Finished', '', 4]);
    assert.deepStrictEqual(is('exited', '', 137), ['Stopped (code 137)', 'bad', 0]);
    assert.deepStrictEqual(is('created'), ['Not started', 'warn', 2]);
});

test('every service of the Coordinator has a name for people', () => {
    const compose = fs.readFileSync(path.join(ROOT, '..', 'deploy', 'docker', 'docker-compose.yaml'), 'utf8');
    const services = [...compose.split(/\n(?=\S)/).find((section) => section.startsWith('services:')).matchAll(/^ {2}([a-z][a-z0-9_-]*):\s*$/gm)].map((m) => m[1]);
    assert.ok(services.length > 15, services.join());
    assert.deepStrictEqual(services.filter((s) => !page(`Object.hasOwn(SERVICES, ${JSON.stringify(s)})`)), []);
});

test('what the updater says, in words', () => {
    const text = page('updateText');
    assert.strictEqual(text(null).mode, 'The update state is not available.');
    assert.match(text({ enabled: false, reason: 'turned off by your administrator' }).mode, /do not come by themselves: turned off by your administrator/);
    assert.match(text({ enabled: true, downloaded: true, version: '1.5.0' }).state, /^Version 1\.5\.0 is ready/);
    assert.match(text({ enabled: true, status: 'downloading', version: '1.5.0', percent: 41 }).state, /41%/);
    assert.match(text({ enabled: true, status: 'error', error: 'no internet' }).state, /no internet/);
});
